"""视频播放引擎：用本机 Chrome + CDP 真实播放，让学习通自己上报进度。

为什么要用浏览器：
    新版 mooc1 的进度接口是 `/mooc-ans/multimedia/log/a/{uid}/{dtoken}`，
    服务端会校验「该 dtoken 是否处于真实播放会话」，纯 requests 直接调返回
    403 code=5。实测在 Chrome 里播放时上报全部 200。

实现：启动一次 Chrome（headless 或 headful），每个视频打开对应的
studentstudy 页面，递归进入 iframe 找到 <video>，设置倍速并播放，
轮询 currentTime 直到播完，然后关页面。
"""
from __future__ import annotations

import base64
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
import websocket

from .config import Config
from .logger import get

log = get("browser")

# 递归进入 iframe，播放所有 <video>，返回每个 video 的状态
# 关键 1：学习通播放器检测 playbackRate>2 就限流（进度不走），所以对外谎报 1，
#         底层用真倍速解码。实测 16x 服务端照收，32x 受视频缓冲限制。
# 关键 2：高倍速下采样会跨过片尾（8x 每 6 秒 = 48 秒进度），所以用 timeupdate
#         持续记录「历史最大进度」和「是否 ended」，避免把播完误判成停滞。
JS_WALK = """(()=>{
  const REAL=__RATE__;
  const TARGET=__TARGET__;       // 目标 objectId，空串表示第一个可见 video
  const SEEK0=__SEEK0__;         // true = 从 0 重播（倍速降级重试时必须真播一遍）
  const DES=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'playbackRate');
  const out=[];
  function matches(v){
    if(!TARGET) return true;
    const s=(v.currentSrc||v.src||'');
    return s.indexOf(TARGET) >= 0;
  }
  function hook(v){
    if(!v.__hooked){
      try{
        Object.defineProperty(v,'playbackRate',{
          configurable:true,
          get(){ return 1; },
          set(x){ try{ DES.set.call(v, REAL); }catch(e){} }
        });
        v.__hooked=true;
      }catch(e){}
    }
    try{ DES.set.call(v, REAL); }catch(e){}
  }
  function track(v){
    if(v.__tracked) return;
    v.__tracked=true;
    v.__maxT=0;
    v.__ended=false;
    try{
      v.addEventListener('timeupdate', function(){
        if(v.currentTime > v.__maxT) v.__maxT = v.currentTime;
      });
      v.addEventListener('ended', function(){ v.__ended = true; });
      v.addEventListener('seeking', function(){
        if(v.currentTime > v.__maxT) v.__maxT = v.currentTime;
      });
    }catch(e){}
  }
  function walk(doc, path, depth){
    if(depth>5) return;
    try{
      const vs=doc.querySelectorAll('video');
      vs.forEach((v,i)=>{
        let isTarget = false;
        try{ isTarget = matches(v); }catch(e){}
        try{
          // 非目标 video 一律暂停：同一页多个视频时，同时播放会互相抢带宽、
          // 播放器还会在其中一个 ended 后卸载元素，导致「video 元素消失」。
          if(!isTarget){
            if(!v.paused){ try{ v.pause(); }catch(e){} }
          }else{
            // 僵死状态：currentTime 有残留值但 duration 还是 0，
            // readyState 会一直卡在 0。只 load 一次——load() 后 currentTime
            // 会被进度记忆恢复成原值，不设标记就会反复 load 死循环。
            if(((v.duration||0) === 0) && (v.currentTime||0) > 0 && !v.__reloaded){
              v.__reloaded = true;
              try{ v.load(); }catch(e){}
            }
            v.muted=true; v.volume=0;
            hook(v); track(v);
            if(v.paused){ const p=v.play(); if(p&&p.catch) p.catch(()=>{}); }
            // 重播：播放器会用服务端记住的进度恢复位置，
            // 不拉回 0 的话「降速重播」几十秒就报完成，服务端根本没收看到新进度。
            // 注意三点：
            //   1) 不要调 v.load()：load 之后播放器会再恢复一次进度，等于白拉；
            //   2) 必须等 metadata 就绪（duration>0）再判断，否则加载瞬间
            //      currentTime 还是 0，会被误判成「已经在开头」而永久关闭重播；
            //   3) 只有真的看到 currentTime 落在 0~5s，才算重播成功。
            if(SEEK0){
              const loaded=(v.duration||0) > 0 && v.readyState >= 1;
              if(!v.__seekTries) v.__seekTries=0;
              if(loaded && v.currentTime > 30 && v.__seekTries < 10){
                try{ v.currentTime=0; }catch(e){}
                v.__seekTries++;
                try{ const p=v.play(); if(p&&p.catch) p.catch(()=>{}); }catch(e){}
              }else if(loaded && v.currentTime <= 5){
                v.__fromZero=true;
              }
            }
          }
        }catch(e){}
        if(isTarget){
          out.push({p:path+'#'+i, t:Math.round(v.currentTime*10)/10,
                    d:Math.round((v.duration||0)*10)/10,
                    max:Math.round((v.__maxT||v.currentTime||0)*10)/10,
                    ended: !!v.__ended,
                    fz: !!v.__fromZero, st: v.__seekTries||0,
                    r:v.readyState, paused:v.paused, rate:REAL});
        }
      });
      doc.querySelectorAll('iframe').forEach((f,i)=>{
        try{ if(f.contentDocument) walk(f.contentDocument, path+'/'+i, depth+1); }catch(e){}
      });
    }catch(e){}
  }
  walk(document,'root',0);
  return JSON.stringify(out);
})()"""

JS_STATE = """(()=>{
  const out=[];
  function walk(doc, path, depth){
    if(depth>5) return;
    try{
      doc.querySelectorAll('video').forEach((v,i)=>{
        out.push({p:path+'#'+i, t:Math.round(v.currentTime*10)/10,
                  d:Math.round((v.duration||0)*10)/10, paused:v.paused, r:v.readyState});
      });
      doc.querySelectorAll('iframe').forEach((f,i)=>{
        try{ if(f.contentDocument) walk(f.contentDocument, path+'/'+i, depth+1); }catch(e){}
      });
    }catch(e){}
  }
  walk(document,'root',0);
  return JSON.stringify(out);
})()"""

# 切到「文档/PDF/课件」卡片
JS_PAUSE_MEDIA = r"""(()=>{
  function walk(d, depth){
    if (depth > 4) return;
    try {
      d.querySelectorAll('video,audio').forEach(v=>{
        try { v.pause(); v.muted = true; } catch(e){}
      });
      d.querySelectorAll('iframe').forEach(f=>{
        try { if (f.contentDocument) walk(f.contentDocument, depth+1); } catch(e){}
      });
    } catch(e){}
  }
  walk(document, 0);
  return 1;
})()"""

JS_VIDEO_RECT = r"""(() => {
  let best = null;
  function walk(doc, depth) {
    if (depth > 4 || best) return;
    try {
      for (const v of doc.querySelectorAll('video')) {
        const r = v.getBoundingClientRect();
        if (v.offsetParent !== null && r.width > 50 && r.height > 50) {
          best = {x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2)};
          return;
        }
      }
      doc.querySelectorAll('iframe').forEach(f => {
        try { if (f.contentDocument) walk(f.contentDocument, depth + 1); } catch (e) {}
      });
    } catch (e) {}
  }
  walk(document, 0);
  return best ? JSON.stringify(best) : '';
})()"""

JS_FORCE_PLAY = r"""(() => {
  const out = {found: 0, playing: 0, dur: 0, t: 0};
  function walk(doc, depth) {
    if (depth > 4) return;
    try {
      const vs = [...doc.querySelectorAll('video')];
      for (const v of vs) {
        out.found++;
        try {
          v.muted = true;                 // 静音才能保证自动播放不被拦
          v.autoplay = true;
          if (v.paused) { const p = v.play(); if (p && p.catch) p.catch(() => {}); }
          out.dur = Math.max(out.dur, Number(v.duration || 0));
          out.t = Math.max(out.t, Number(v.currentTime || 0));
          if (!v.paused) out.playing++;
        } catch (e) {}
      }
      doc.querySelectorAll('iframe').forEach(f => {
        try { if (f.contentDocument) walk(f.contentDocument, depth + 1); } catch (e) {}
      });
    } catch (e) {}
  }
  walk(document, 0);
  return JSON.stringify(out);
})()"""

JS_FACE_REGION = r"""(() => {
  const sels = ['.chapterVideoFaceMaskDiv', '[class*="faceMask"]', '[class*="qrcode"]',
                '[class*="QRCode"]', '[id*="qrcode"]', 'canvas'];
  function walk(doc, depth) {
    if (depth > 4) return null;
    try {
      for (const sel of sels) {
        for (const el of doc.querySelectorAll(sel)) {
          const r = el.getBoundingClientRect();
          if (el.offsetParent !== null && r.width > 120 && r.height > 120) {
            return {x: Math.max(0, r.left), y: Math.max(0, r.top),
                    width: Math.min(r.width, 900), height: Math.min(r.height, 900)};
          }
        }
      }
      for (const f of doc.querySelectorAll('iframe')) {
        try { if (f.contentDocument) { const r2 = walk(f.contentDocument, depth + 1); if (r2) return r2; } } catch (e) {}
      }
    } catch (e) {}
    return null;
  }
  const r = walk(document, 0);
  return r ? JSON.stringify(r) : '';
})()"""

JS_FACE_STATE = r"""(() => {
  let visible = 0, paused = -1, t = 0, dur = 0, hasVideo = 0;
  function walk(doc, depth) {
    if (depth > 4) return;
    try {
      for (const v of doc.querySelectorAll('video')) {
        hasVideo++;
        const r = v.getBoundingClientRect();
        const vis = !!(v.offsetParent !== null && r.width > 50 && r.height > 50);
        if (vis) {
          visible++;
          if (v.paused) paused = 1; else if (paused !== 0) paused = 0;
          t = Math.max(t, Number(v.currentTime || 0));
          dur = Math.max(dur, isFinite(v.duration) ? Number(v.duration || 0) : 0);
        }
      }
      doc.querySelectorAll('iframe').forEach(f => {
        try { if (f.contentDocument) walk(f.contentDocument, depth + 1); } catch (e) {}
      });
    } catch (e) {}
  }
  walk(document, 0);
  const mask = document.querySelector('.chapterVideoFaceMaskDiv, [class*="faceMask"]');
  return JSON.stringify({hasVideo: hasVideo, visible: visible, paused: paused,
                         t: t, dur: dur, hasMask: !!mask});
})()"""

JS_FACE_CONFIRM = r"""(() => {
  // 常见人脸页的"开始验证 / 同意 / 继续"按钮
  const words = ['开始验证', '开始人脸', '同意并继续', '同意', '继续', '开始采集', '开始检测', '确认'];
  let n = 0;
  function walk(doc, depth) {
    if (depth > 4) return;
    try {
      const els = [...doc.querySelectorAll('button,a,div,span')];
      for (const e of els) {
        const t = (e.innerText || '').replace(/\s+/g, '').trim();
        if (!t || t.length > 12) continue;
        if (words.some(w => t === w || t.includes(w))) {
          try { e.click(); n++; } catch (err) {}
          if (n >= 3) return;
        }
      }
      doc.querySelectorAll('iframe').forEach(f => {
        try { if (f.contentDocument) walk(f.contentDocument, depth + 1); } catch (err) {}
      });
    } catch (err) {}
  }
  walk(document, 0);
  return n;
})()"""

JS_OPEN_VIDEO_CARD = r"""(()=>{
  const title = __TITLE__;
  let clicked = 0;
  function walk(doc, depth){
    if (depth > 4) return;
    try{
      // 兜底：常见"开始/验证"类元素（按 class/id 命中）
      const auto = [...doc.querySelectorAll(
        '[class*="start"],[class*="verify"],[class*="begin"],[id*="start"],[id*="verify"],video,canvas'
      )];
      auto.slice(0, 4).forEach(e => { try { e.click(); clicked++; } catch (err) {} });

      const cands = [...doc.querySelectorAll('a,li,div,span')].filter(e => {
        const t = (e.innerText || '').replace(/\s+/g, ' ').trim();
        if (!t || t.length > 60) return false;
        if (title && t.indexOf(title) >= 0) return true;
        return /\.mp4|视频/.test(t);
      });
      cands.slice(0, 2).forEach(e => { try { e.click(); clicked++; } catch (err) {} });
      doc.querySelectorAll('iframe').forEach(f => {
        try { if (f.contentDocument) walk(f.contentDocument, depth + 1); } catch (err) {}
      });
    } catch (err) {}
  }
  walk(document, 0);
  return clicked;
})()"""

JS_OPEN_DOC = """(()=>{
  let clicked=0;
  const want=/文档|PDF|pdf|课件|阅读|资料/;
  document.querySelectorAll('.tabtags span,.posCatalog_select,a,li,span').forEach(e=>{
    const t=(e.innerText||'').trim();
    if(t && t.length<12 && want.test(t)){ try{ e.click(); clicked++; }catch(x){} }
  });
  return clicked;
})()"""

# 递归滚动所有可滚动容器到「底部」，并尝试翻到最后一页。
# 学习通的课件任务点要滑到最底才算完成，光靠 scrollBy 小步移动，
# 长课件滚不到头。
JS_SCROLL = """(()=>{
  let n=0, atBottom=0, containers=0;
  function walk(doc, depth){
    if(depth>5) return;
    try{
      const cands=[doc.scrollingElement, doc.documentElement, doc.body,
        ...doc.querySelectorAll('.pdfViewer,.scrollDiv,.viewerContainer,.pdf-container,[class*=scroll],[class*=viewer]')];
      cands.forEach(el=>{
        try{
          if(!el || el.scrollHeight===undefined) return;
          containers++;
          const maxTop = Math.max(0, (el.scrollHeight||0) - (el.clientHeight||0));
          if(maxTop <= 2){ atBottom++; return; }
          // 先小步推进，触底后直接定位到底
          if((el.scrollTop||0) + 400 < maxTop){
            if(el.scrollBy) el.scrollBy(0, 400);
            else el.scrollTop = (el.scrollTop||0) + 400;
          }else{
            el.scrollTop = maxTop;
            atBottom++;
          }
          n++;
        }catch(e){}
      });
      // 翻页到底：点「下一页」直到没有下一页
      doc.querySelectorAll('.next,.nextPage,.pdf-next,[class*=nextPage],.turn-next').forEach(b=>{
        try{
          const dis = b.disabled || (b.className||'').toString().includes('disabled');
          if(!dis){ b.click(); n++; }
        }catch(e){}
      });
      doc.querySelectorAll('iframe').forEach(f=>{
        try{ if(f.contentDocument) walk(f.contentDocument, depth+1); }catch(e){}
      });
    }catch(e){}
  }
  walk(document,0);
  return JSON.stringify({scrolled:n, atBottom:atBottom, containers:containers});
})()"""

# ---------------------------------------------------------------- 共用 JS 工具 ----
# 题干清洗 / 判断题归一 / 选项抽取。JS_WORK_PICK 与 JS_FILL 都复用这段，
# tools/selftest_js.py 会把 JS_UTIL 单独交给 node 跑单元测试。
#
# 为什么要有 optPairs：
#   旧实现用 `.answerBg,[class*=option],[class*=Option],.mark_letter li` 的并集取选项，
#   容器和容器里的字母 span（class 里带 option）会各命中一次，于是每个真选项后面
#   多出一条只有字母的假选项，解析出来长这样：
#       [('A','数量性'), ('B','A'), ('B','总体性'), ('D','B'), ...]
#   AI 看到 "B. A" 这种选项，选项字母还会错位，多选必然翻车。
#   现在只认容器选择器，字母从 span[data] 取，同一个字母只留第一条。
JS_UTIL = r"""
const _norm=s=>(s||'').replace(/\s+/g,'').toUpperCase();
const _TRUE_RE=/^(对|正确|√|是|真|TRUE|T|Y|YES)/;
const _FALSE_RE=/^(错|错误|×|X|否|假|FALSE|F|N|NO)/;
function judgeValue(text){
  const t=_norm(text).replace(/^[\s:：.、,，)）]+/,'');
  if(!t) return '';
  if(_TRUE_RE.test(t)) return '正确';
  if(_FALSE_RE.test(t)) return '错误';
  // 带选项字母的写法："A.对" / "B、错"
  const m=t.match(/^[A-Z][\s:：.、．)）,，]+(.+)$/);
  if(m){
    if(_TRUE_RE.test(m[1])) return '正确';
    if(_FALSE_RE.test(m[1])) return '错误';
  }
  return '';
}
const _TYPE_WORDS='单选题|多选题|判断题|不定项|多项选择|单项选择|填空题|简答题|论述题|名词解释|计算题|分析题|案例|配伍题|其他';
const _ANCHOR=new RegExp('\\d{1,3}\\s*[.、．]\\s*[（(【]\\s*(?:'+_TYPE_WORDS+')');
const _SECTION=new RegExp('[一二三四五六七八九十]{1,2}\\s*[.、．]\\s*[（(【]?\\s*(?:'+_TYPE_WORDS+')');
const _HEADER_RE=/题量\s*[:：]\s*\d|满分\s*[:：]\s*\d|作答时间|作业暂时保存|智能分析/;
// 答案回顾页/详情页才会出现的标记：题干到这儿就该截断
const _ANSWER_MARK=/我的答案\s*[:：]|正确答案\s*[:：]|答案解析\s*[:：]|参考答案\s*[:：]/;
function splitType(raw){
  const s=(raw||'').replace(/\s+/g,' ').trim();
  // 括号里可能是「简答题]」这种畸形写法，所以 ] 也要排除
  const m=s.match(/^[（(【]\s*([^）)】\]]{1,16})[)）】\]]+\s*/);
  if(m && new RegExp('('+_TYPE_WORDS+')').test(m[1])){
    return {type:m[1].replace(/\s*[,，].*$/,'').trim(), bracket:m[1],
            stem:s.slice(m[0].length).trim()};
  }
  return {type:'', bracket:'', stem:s};
}
function cleanStem(raw){
  let s=(raw||'').replace(/\s+/g,' ').trim();
  if(!s) return '';
  const m=s.match(_ANCHOR);
  let from=1;
  if(m){
    // 卷头（题量/满分/作答时间/一.填空题…）全在题目锚点之前，直接切掉
    from=m[0].length;
    if(m.index>0) s=s.slice(m.index);
  }else if(_HEADER_RE.test(s)){
    const n=s.match(/\d{1,3}\s*[.、．]/);
    if(n && n.index>0){ s=s.slice(n.index); from=n[0].length; }
  }
  // 同一个容器里可能塞着整张卷子：截到下一题 / 下一大题之前
  const g=new RegExp(_ANCHOR.source,'g');
  g.lastIndex=from;
  const nx=g.exec(s);
  if(nx && nx.index>0) s=s.slice(0,nx.index);
  const sg=new RegExp(_SECTION.source,'g');
  sg.lastIndex=from;
  const ns=sg.exec(s);
  if(ns && ns.index>0) s=s.slice(0,ns.index);
  // 回顾页的「我的答案：」「正确答案：」不是题干的一部分
  const am=s.match(_ANSWER_MARK);
  if(am && am.index>0) s=s.slice(0,am.index);
  s=s.replace(/^\s*\d{1,3}\s*[.、．]\s*/,'');
  s=s.replace(/^[\s,，、.。:：;；]+/,'');
  return s.trim();
}
function headerJunk(s){
  const t=(s||'').replace(/\s+/g,'');
  if(!t) return true;
  if(/^[\d\s.、．,，]*$/.test(t)) return true;
  return _HEADER_RE.test(t) && !/\d\s*[.、．]\s*[（(【]/.test(t);
}
function _letterOf(bg){
  // 选择题：<span class="num_option" data="A">A</span>
  // 判断题：<span class="num_option" data="true">A</span> —— data 是布尔值，
  //        真正能当字母用的只有 span 自己的文本。
  // 章节测验：<label><input type="radio" value="A">A</label>
  const pick=s=>{
    const t=String((s&&s.innerText)||'').replace(/\s+/g,'').toUpperCase();
    return /^[A-Z]$/.test(t) ? t : '';
  };
  try{
    const sp=bg.querySelector('span.num_option');
    const l=pick(sp);
    if(l) return l;
  }catch(e){}
  try{
    const inp=bg.querySelector('input[value]');
    if(inp){
      const v=String(inp.value||'').replace(/\s/g,'').toUpperCase();
      if(/^[A-Z]$/.test(v)) return v;
    }
  }catch(e){}
  try{
    const sp=bg.querySelector('span[data]');
    const l=pick(sp);
    if(l) return l;
    const d=String(sp.getAttribute('data')||'').replace(/[^A-Za-z]/g,'').toUpperCase();
    if(d.length===1) return d;
  }catch(e){}
  try{
    const m=String(bg.innerText||'').replace(/\s+/g,' ').trim()
      .match(/^([A-Za-z])(?:\s|[、.．:：)）])/);
    if(m) return m[1].toUpperCase();
  }catch(e){}
  try{
    const d=String(bg.getAttribute('data')||'').replace(/[^A-Za-z]/g,'').toUpperCase();
    if(d.length===1) return d;
  }catch(e){}
  return '';
}
function _textOf(bg){
  // 章节测验：选项正文在 <a class="fl after"> 里，label 里只有字母
  try{
    const a=bg.querySelector('a.after, a.fl.after');
    if(a){
      const t=(a.innerText||'').replace(/\s+/g,' ').trim();
      if(t) return t.slice(0,200);
    }
  }catch(e){}
  let t=(bg.innerText||'').replace(/\s+/g,' ').trim();
  const l=_letterOf(bg);
  // 前缀可能是 "A"、"A."、"A "、"A、" 各种写法，统一剥掉
  if(l && t.toUpperCase().indexOf(l)===0) t=t.slice(l.length);
  t=t.replace(/^[\s、.．:：)）]+/,'').trim();
  const m=t.match(/^([A-Za-z])\s*[、.．:：)）]\s*(.*)$/);
  if(m) t=(m[2]||'').trim();
  return t;
}
function optPairs(el){
  const out=[], seen=Object.create(null);
  // .answerBg = 作业页；ul.Zy_ulTop li = 章节测验
  const boxes=el.querySelectorAll(
    '.answerBg, .answerBg2, .mark_letter li, .optionLi li, ul.Zy_ulTop li, ul.Zy_ulBottom li');
  for(let i=0;i<boxes.length;i++){
    const bg=boxes[i];
    let k=_letterOf(bg);
    const v=_textOf(bg);
    if(!v) continue;
    if(!k || seen[k]){
      if(k && seen[k]) continue;
      for(let c=0;c<26;c++){ const L=String.fromCharCode(65+c); if(!seen[L]){ k=L; break; } }
    }
    if(!k || seen[k]) continue;
    seen[k]=1;
    out.push({k:k, v:v.slice(0,200)});
  }
  return out;
}
function stemOf(el){
  const cands=[];
  ['.Zy_TItle','.mark_name','.question-title','.stem','.TiMu_title'].forEach(sel=>{
    try{ el.querySelectorAll(sel).forEach(n=>{ if(cands.indexOf(n)<0) cands.push(n); }); }catch(e){}
  });
  cands.push(el);
  // 依次试：第一个「不是卷头」的候选才算题干
  for(let i=0;i<cands.length;i++){
    const st=splitType(cleanStem(cands[i].innerText||''));
    if(st.stem && st.stem.length>=3 && !headerJunk(st.stem)) return st;
  }
  return {type:'', bracket:'', stem:''};
}
// 题干候选退化成整个容器时，选项文字会被一起吞进来：在第一个选项处截断
function cutAtFirstOption(stem, opts){
  if(!stem || !opts || !opts.length) return stem;
  const v=opts[0].v;
  if(!v) return stem;
  const i=stem.indexOf(v);
  return (i>6) ? stem.slice(0,i).trim() : stem;
}
"""

# 找题目卡片：章节测验用 .TiMu，作业作答页用 .questionLi，两种都支持
JS_WORK_PICK = (
    "(()=>{\n"
    + JS_UTIL
    + r"""
  let best=null, bestN=0, bestSel='';
  const CAND=['.TiMu','.questionLi','[class*=questionLi]'];
  function score(doc){
    let n=0, sel='';
    for(const s of CAND){
      try{
        const c=doc.querySelectorAll(s).length;
        if(c>n){ n=c; sel=s; }
      }catch(e){}
    }
    return {n:n, sel:sel};
  }
  function walk(doc, depth){
    if(depth>5) return;
    try{
      const sc=score(doc);
      if(sc.n>bestN){ bestN=sc.n; best=doc; bestSel=sc.sel; }
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  if(!best || !bestSel) return JSON.stringify({n:0, items:[], dropped:0});
  const out={n:0, sel:bestSel, title:'', items:[], dropped:0};
  const tt=best.querySelector('.Zy_TItle');
  out.title=((tt&&tt.innerText)||'').replace(/\s+/g,' ').slice(0,120);

  [...best.querySelectorAll(bestSel)].slice(0,80).forEach(el=>{
    const st=stemOf(el);
    const opts=optPairs(el);
    const stem=cutAtFirstOption(st.stem, opts);

    // 题干为空 / 只剩卷头：这一条是版面容器或成绩栏，拿去答题只会瞎填
    if(!stem || headerJunk(stem)){ out.dropped++; return; }

    const q={id:'', type:st.type, stem:stem.slice(0,1200), opts:opts,
             imgs:[], rect:null, score:0};
    q.id=el.getAttribute('data')||el.getAttribute('questionid')
         ||el.getAttribute('data-questionid')||'';
    const raw=((el.querySelector('.Zy_TItle')||el).innerText||'').replace(/\s+/g,' ');
    // 题型和分值优先从「(单选题, 20分)」这个括号里取，取不到才退到全文正则
    let bracket=st.bracket||'';
    if(!bracket){
      const bm=raw.match(/[（(【]\s*([^）)】]{1,16})[)）】]/);
      if(bm) bracket=bm[1];
    }
    if(!q.type && bracket){
      const tm=bracket.match(new RegExp('('+_TYPE_WORDS+')'));
      if(tm) q.type=tm[1];
    }
    const sm=bracket.match(/(\d+(?:\.\d+)?)\s*分/);
    if(sm) q.score=parseFloat(sm[1])||0;

    el.querySelectorAll('img').forEach(im=>{
      const src=im.currentSrc||im.src||'';
      if(src) q.imgs.push({src:src.slice(0,300), w:im.naturalWidth||0, h:im.naturalHeight||0});
    });
    const r=el.getBoundingClientRect();
    if(r && r.width>0) q.rect={x:Math.round(r.left), y:Math.round(r.top),
                               w:Math.round(r.width), h:Math.round(r.height)};
    out.items.push(q);
  });
  out.n=out.items.length;
  return JSON.stringify(out);
})()"""
)

# 填答案：选择题点选项、判断题按「正确/错误 ↔ 对/错/√/×」比对。
# 判断题页面的 input#answer{qid} 存的是选项字母（A/B），不是「正确」两个字，
# 所以这类题只校验「确实点中了某个选项」，不能拿 want 去比 input。
JS_FORCE_FILL = r"""(()=>{
  const qs=[...document.querySelectorAll('.TiMu, .questionLi, div[id^="question"]')];
  let scanned=0, fixed=0;
  qs.forEach(q=>{
    scanned++;
    const chosen=q.querySelector('input[type=radio]:checked, input[type=checkbox]:checked, .answerBg.active, .answerBg.cur');
    if(chosen) return;
    const boxes=[...q.querySelectorAll('.answerBg, .answerBg2, ul.optionLi li, .mark_letter li, ul.Zy_ulTop li, ul.Zy_ulBottom li')];
    if(!boxes.length) return;
    try{
      boxes[0].click();
      const inp=boxes[0].querySelector('input');
      if(inp){ inp.checked=true; }
      fixed++;
    }catch(e){}
  });
  return JSON.stringify({scanned:scanned, fixed:fixed});
})()"""

JS_FILL = (
    "(()=>{\n"
    + JS_UTIL
    + r"""
  const pairs=__PAIRS__;
  const details=[];
  let filled=0;

  function boxesOf(q){
    let b=Array.from(q.querySelectorAll('.answerBg, .answerBg2'));
    if(!b.length) b=Array.from(q.querySelectorAll('.mark_letter li, .optionLi li, ul.Zy_ulTop li, ul.Zy_ulBottom li'));
    return b;
  }

  pairs.forEach(p=>{
    const qid=String(p.qid);
    const letters=(p.letters||[]).map(x=>String(x).toUpperCase());
    const want=letters.slice().sort().join('');
    const match=(p.match||'').toString();
    const wantJudge=judgeValue(match);
    const q=document.getElementById('question'+qid)
           || document.querySelector('.questionLi[data="'+qid+'"]')
           || document.querySelector('.TiMu[data="'+qid+'"]')
           || document.querySelector('[data="'+qid+'"]');
    if(!q){ details.push({qid:qid, ok:false, reason:'题目节点没找到'}); return; }

    function clickOnce(){
      let n=0;
      boxesOf(q).forEach(bg=>{
        const L=_letterOf(bg);
        const T=_textOf(bg);
        let hit=false;
        if(letters.length>0) hit = !!L && letters.indexOf(L)>=0;
        else if(wantJudge) hit = judgeValue(T)===wantJudge;
        else if(match) hit = T.replace(/\s+/g,'').indexOf(match.replace(/\s+/g,''))>=0;
        if(hit){
          try{ bg.click(); }catch(e){}
          try{ const inp=bg.querySelector('input'); if(inp){ inp.click(); inp.checked=true; } }catch(e){}
          n++;
        }
      });
      return n;
    }

    function readInp(){
      const el=document.getElementById('answer'+qid);
      return el?_norm(el.value):'';
    }
    function same(){
      const a=readInp().split('').sort().join('');
      const b=want.split('').sort().join('');
      return !!b && a===b;
    }

    // 草稿里可能已经有答案：input 一旦就等于目标，别再点——
    // 多选是复选框，重复点会把已选中的取消掉。
    const pre=readInp();
    const preOk=!!want && pre.split('').sort().join('')===want.split('').sort().join('');
    let clicked=preOk ? 0 : clickOnce();

    // 判断/文本匹配型：点中即算成功
    if(letters.length===0){
      const ok=clicked>0;
      if(ok) filled++;
      const el=document.getElementById('answer'+qid);
      details.push({qid:qid, ok:ok, clicked:clicked, mode:wantJudge?'judge':'text',
                    value: el?el.value:null, want: wantJudge||match});
      return;
    }

    // 点完必须回读 input：只点不校验会提交空卷
    if(clicked>0 && !same()){
      try{ clicked+=clickOnce(); }catch(e){}
    }

    // 章节测验没有隐藏 input#answer{qid}，答案就在 radio 上，
    // 这种情况以「点中了」为准，别去回读一个不存在的 input 然后判失败。
    const hasInp=!!document.getElementById('answer'+qid);
    let forced=false;
    if(hasInp && !same()){
      try{
        const el=document.getElementById('answer'+qid);
        el.value=want;
        el.setAttribute('value',want);
        el.dispatchEvent(new Event('input',{bubbles:true}));
        el.dispatchEvent(new Event('change',{bubbles:true}));
        forced=true;
      }catch(e){}
    }

    const ok = want ? (same() || (!hasInp && clicked>0)) : (clicked>0);
    if(ok) filled++;
    const el2=document.getElementById('answer'+qid);
    details.push({qid:qid, ok:ok, clicked:clicked, forced:forced,
                  value: el2?el2.value:null, want: want});
  });
  return JSON.stringify({filled:filled, details:details});
})()"""
)


@dataclass
class PlayResult:
    ok: bool = False
    played: float = 0.0
    total: float = 0.0
    note: str = ""


def _render_bar(cur: float, dur: float, rate: float, title: str = "", width: int = 28) -> str:
    """一行进度条： ███████░░░░░ 62.3%  198/317s 8x  视频标题 """
    pct = (cur / dur * 100.0) if dur > 0 else 0.0
    pct = max(0.0, min(100.0, pct))
    filled = int(round(pct / 100.0 * width))
    bar = "█" * filled + "░" * (width - filled)
    name = (title[:28] + "…") if len(title) > 29 else title
    return f"  {bar} {pct:5.1f}%  {cur:4.0f}/{dur:.0f}s  {rate:>4.1f}x  {name}"


class _ProgressLine:
    """终端里原地刷新的单行进度条（Windows 也稳）。"""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._last = ""

    def update(self, text: str, ratio: float | None = None) -> None:
        if not self.enabled:
            return
        self._last = text
        # 进度数据先喂给 ui.STATE：Web 端靠它画进度条（没有仪表盘也要喂）
        if ratio is not None:
            try:
                from . import ui

                ui.progress("video", ratio, text)
            except Exception:  # noqa: BLE001
                pass
        if os.environ.get("SUPERSTAR_NO_PROGRESS"):
            return          # Web 端已有进度条，日志里不要再来一条
        try:
            from . import ui

            if ui.active():
                return      # 仪表盘自己在画，别再往 stdout 输出
        except Exception:  # noqa: BLE001
            pass
        try:
            sys.stdout.write("\r" + text.ljust(96))
            sys.stdout.flush()
        except Exception:  # noqa: BLE001
            pass

    def clear(self) -> None:
        if not self.enabled or not self._last:
            return
        try:
            from . import ui

            if ui.active():
                self._last = ""      # 仪表盘模式下不要往 stdout 擦行，否则会把分栏冲花
                return
        except Exception:  # noqa: BLE001
            pass
        try:
            sys.stdout.write("\r" + " " * 96 + "\r")
            sys.stdout.flush()
        except Exception:  # noqa: BLE001
            pass
        self._last = ""


LAST_ACTIVE = None      # 最近激活的播放器（Web 桥抓截图用）
FACE_PLAYER = None      # 检测到人脸的那张标签页，桥接层优先用它截图
FACE_LOCK = threading.Lock()   # 人脸核验串行：一次只处理一个泳道
FACE_LAST_OK = 0.0             # 本轮最近一次核验通过的时间戳


class VideoPlayer:
    """一个可复用多次播放的 Chrome 实例。"""

    def __init__(
        self,
        cfg: Config,
        cookies: dict[str, str],
        port: int | None = None,
        profile_dir: Path | None = None,
        label: str = "",
        target_id: str = "",
    ):
        self.cfg = cfg
        self.vcfg = cfg.video
        self.cookies = cookies
        self.proc: subprocess.Popen | None = None
        self.ws: websocket.WebSocket | None = None
        self.tab_id: str = ""
        self._mid = 0
        self.face_hook = None   # 由 tasks 注入：用接口提交人脸
        self._port = port or self.vcfg.port
        self._profile = Path(profile_dir) if profile_dir else Path(self.vcfg.profile_dir)
        self.label = label
        self._target_id = target_id      # 非空 = 挂到已有浏览器的一个标签页（不自己启进程）
        self._last_url = ""              # 最近一次导航的 URL，用于复用标签页

    # ------------------------------------------------------------------ 生命周期 ----
    def __enter__(self) -> "VideoPlayer":
        self.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def start(self) -> None:
        if self.ws is not None:
            return
        if self._target_id:
            # 挂到同一浏览器的某个标签页：不启动进程、不注入 cookie
            # （cookie 由宿主浏览器共享，重复注入反而会清掉别人的登录态）
            url = f"ws://127.0.0.1:{self._port}/devtools/page/{self._target_id}"
            self.ws = websocket.create_connection(url, timeout=30, suppress_origin=True)
            self.tab_id = self._target_id
            log.debug("挂载标签页 %s（端口 %s）", self._target_id[:10], self._port)
            return
        chrome = self.vcfg.chrome_path
        if not Path(chrome).exists():
            for cand in (
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            ):
                if Path(cand).exists():
                    chrome = cand
                    break
        if not Path(chrome).exists():
            raise RuntimeError("找不到 Chrome/Edge，可在 config.ini [video] chrome_path 指定路径")

        profile = self._profile
        profile.mkdir(parents=True, exist_ok=True)
        args = [
            chrome,
            f"--remote-debugging-port={self._port}",
            "--remote-allow-origins=*",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--autoplay-policy=no-user-gesture-required",
            "--mute-audio",
            "--disable-blink-features=AutomationControlled",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--window-size=1280,800",
            "about:blank",
        ]
        if self.vcfg.headless:
            args.insert(1, "--headless=new")

        # 人脸核验：用假摄像头喂预置视频（Y4M），实现自动过人脸
        _y4m = (os.environ.get("SUPERSTAR_FACE_Y4M")
                or (getattr(getattr(self.cfg, "face", None), "y4m", "") or "")).strip()
        if _y4m:
            _p = Path(_y4m)
            if not _p.is_absolute():
                _p = (Path(self.cfg.storage.data_dir).parent / _y4m).resolve()
            if _p.exists():
                args.insert(1, "--use-fake-ui-for-media-stream")
                args.insert(2, "--use-fake-device-for-media-stream")
                args.insert(3, f"--use-file-for-fake-video-capture={_p}")
                log.info("人脸自动化：假摄像头视频源 %s", _p.name)
            else:
                log.warning("人脸视频不存在，退化为人工：%s", _p)
        # 浏览器必须和 API 走同一个出口：否则同一会话一半请求来自代理、一半来自本机，
        # 学习通看到的"同会话双出口"，风控分反而更高。
        _proxy = (getattr(self.cfg.network, "proxy", "") or "").strip()
        if _proxy:
            args.insert(1, f"--proxy-server={_proxy}")
            args.insert(2, "--proxy-bypass-list=<-loopback>")
            log.info("Chrome 走代理: %s", _proxy)

        log.info("启动浏览器 (%s)...", "headless" if self.vcfg.headless else "有窗口")
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not self._wait_devtools():
            raise RuntimeError("Chrome DevTools 未就绪，端口被占用或启动失败")
        self._open_tab()
        self._inject_cookies()

    def close(self) -> None:
        try:
            if self.ws is not None:
                self.ws.close()
        except Exception:  # noqa: BLE001
            pass
        self.ws = None
        if self._target_id:
            return          # 挂载模式：不关宿主浏览器
        if self.proc is not None and not self.vcfg.keep_open:
            try:
                if sys.platform == "win32":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                    )
                else:
                    self.proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            self.proc = None

    # ------------------------------------------------------------------ CDP 基础 ----
    def _wait_devtools(self, timeout: int = 30) -> bool:
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                if requests.get(f"http://127.0.0.1:{self._port}/json/version", timeout=2).ok:
                    return True
            except requests.RequestException:
                pass
            time.sleep(0.4)
        return False

    def _open_tab(self) -> None:
        self.cookies  # noqa: B018
        try:
            tab = requests.put(f"http://127.0.0.1:{self._port}/json/new?about:blank", timeout=6).json()
            self.tab_id = tab.get("id", "")
            ws_url = tab["webSocketDebuggerUrl"]
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"新建标签页失败: {exc}") from exc
        self.ws = websocket.create_connection(ws_url, timeout=30, suppress_origin=True)

    def _inject_cookies(self) -> None:
        # 先清空 profile 里残留的旧 cookie。
        # 旧 cookie 可能带着风控标记，会让 study 页 302 到 antispiderShowVerify，
        # 表现就是「页面里没找到 video」，而同一 session 的 requests 却是正常的。
        try:
            self._send("Network.clearBrowserCookies", {})
            time.sleep(0.3)
        except Exception as exc:  # noqa: BLE001
            log.debug("清空 cookie 失败（忽略）: %s", exc)
        for k, v in self.cookies.items():
            self._send("Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
        time.sleep(0.3)
        time.sleep(1.0)

    def _ensure_ws(self) -> None:
        """CDP 连接掉了：优先重连到"原来那个标签页"，实在没有才新开。"""
        if self.ws is not None:
            return
        log.warning("CDP 连接已断开，尝试重连…")
        try:
            targets = requests.get(f"http://127.0.0.1:{self._port}/json/list", timeout=5).json()
            pages = [t for t in targets if t.get("type") == "page"]
            if self.tab_id:
                pages.sort(key=lambda t: 0 if t.get("id") == self.tab_id else 1)
            if pages:
                ws_url = pages[0].get("webSocketDebuggerUrl")
                self.tab_id = pages[0].get("id", self.tab_id)
                self.ws = websocket.create_connection(ws_url, timeout=30, suppress_origin=True)
                self._send("Page.enable")
                self._send("Runtime.enable")
                log.info("CDP 重连成功（附着已有标签页 %s）", (pages[0].get("url") or "")[:60])
                self._grant_camera()
                return
        except Exception as exc:  # noqa: BLE001
            log.debug("附着已有标签页失败: %s", exc)

        try:
            self._open_tab()
            if getattr(self, "_last_url", ""):
                try:
                    self._send("Page.navigate", {"url": self._last_url})
                    time.sleep(2)
                except Exception:  # noqa: BLE001
                    pass
            log.info("CDP 重连成功（新建标签页）")
        except Exception as exc:  # noqa: BLE001
            raise NetworkError(f"浏览器连接已断开且重连失败: {exc}") from exc

    def _send(self, method: str, params: dict | None = None) -> int:
        self._ensure_ws()
        self._mid += 1
        self.ws.send(json.dumps({"id": self._mid, "method": method, "params": params or {}}))
        return self._mid

    def _eval(self, expr: str, budget: float = 14.0) -> str:
        self._ensure_ws()
        i = self._send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        t0 = time.time()
        while time.time() - t0 < budget:
            try:
                self.ws.settimeout(1.5)
                raw = self.ws.recv()
            except Exception:  # noqa: BLE001
                continue
            if not raw:
                continue
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            if m.get("id") == i:
                res = m.get("result", {}).get("result", {})
                if "value" in res:
                    return str(res["value"])
                return ""
        return ""

    def stop_media(self) -> None:
        """把页面里所有 <video> 暂停并静音。

        章测/文档泳道打开章节页时，页内视频可能自动播放，和视频泳道抢带宽，
        表现就是"视频突然长时间无进展"。这里顺手掐掉。
        """
        try:
            self._eval(JS_PAUSE_MEDIA, 6)
        except Exception:  # noqa: BLE001
            pass

    def force_play(self) -> str:
        """强制播放：先 JS play()，仍没播就发一次真实鼠标点击（绕过 autoplay 限制）。"""
        info = ""
        try:
            info = self._eval(JS_FORCE_PLAY, 12) or ""
            if info:
                log.info("恢复播放(JS): %s", info)
            else:
                # 空返回说明 evaluate 没拿到结果：打个最简诊断，便于定位
                probe = self._eval("document.querySelectorAll('video').length", 8)
                log.warning("恢复播放(JS) 无返回；页面 video 数量=%s", probe or "取不到")
        except Exception as exc:  # noqa: BLE001
            log.warning("恢复播放(JS) 失败: %s", exc)
        try:
            st = json.loads(info) if info else {}
        except ValueError:
            st = {}
        if st.get("playing", 0) >= 1:
            return info

        # JS 没播起来：用 CDP 发真实点击
        try:
            raw = self._eval(JS_VIDEO_RECT, 8)
            rect = json.loads(raw) if raw else None
        except Exception:  # noqa: BLE001
            rect = None
        if rect:
            for kind in ("mousePressed", "mouseReleased"):
                try:
                    self._send("Input.dispatchMouseEvent", {
                        "type": kind, "x": rect["x"], "y": rect["y"],
                        "button": "left", "clickCount": 1
                    })
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(1.2)
            try:
                info2 = self._eval(JS_FORCE_PLAY, 12) or ""
                log.info("恢复播放(点击后): %s", info2)
                return info2
            except Exception:  # noqa: BLE001
                pass
        else:
            log.warning("没找到可见播放器区域，无法点击")
        return info

    def _try_h5_face(self) -> bool:
        """用移动端 UA 重开本章，让人脸页走 H5 摄像头采集（假摄像头喂帧）。"""
        url = getattr(self, "_last_url", "") or ""
        if not url:
            return False
        mobile_ua = ("Mozilla/5.0 (Linux; Android 13; MI 13) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
        try:
            self._send("Emulation.setUserAgentOverride", {
                "userAgent": mobile_ua, "platform": "Android",
                "acceptLanguage": "zh-CN,zh;q=0.9",
            })
            self._send("Emulation.setDeviceMetricsOverride", {
                "width": 412, "height": 915, "deviceScaleFactor": 2.6, "mobile": True,
            })
            log.info("人脸: 切换到移动端 UA，尝试 H5 摄像头核验")
            self._navigate(url)
            time.sleep(4)
            for _ in range(3):
                try:
                    self._eval(JS_FACE_CONFIRM, 8)
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(5)
                if self._face_passed():
                    log.info("人脸: H5 核验通过")
                    return True
                try:
                    txt = self._eval(
                        "document.body ? document.body.innerText.slice(0,300) : ''", 8) or ""
                    if "app" in txt.lower() and "人脸" in txt:
                        log.warning("人脸: H5 页面仍要求使用 App")
                        break
                except Exception:  # noqa: BLE001
                    pass
        except Exception as exc:  # noqa: BLE001
            log.debug("H5 人脸尝试失败: %s", exc)
        finally:
            try:
                self._send("Emulation.clearDeviceMetricsOverride", {})
            except Exception:  # noqa: BLE001
                pass
        return False

    def _grant_camera(self) -> None:
        """显式授予摄像头权限，并让 getUserMedia 总是返回假设备。"""
        try:
            self._send("Browser.grantPermissions", {
                "origin": "https://mooc1.chaoxing.com",
                "permissions": ["audioCapture", "videoCapture"],
            })
        except Exception as exc:  # noqa: BLE001
            log.debug("grantPermissions 失败: %s", exc)
        js = r"""(() => {
          if (!navigator.mediaDevices) return;
          const md = navigator.mediaDevices;
          if (md.__camPatched) return;
          md.__camPatched = true;
          const orig = md.getUserMedia.bind(md);
          md.getUserMedia = (c) => orig(c && c.video ? { video: true, audio: false }
                                                   : (c || { video: true, audio: false }));
          md.enumerateDevices = () => Promise.resolve([
            {kind: 'videoinput', label: 'HD Webcam', deviceId: 'default',
             groupId: 'g1', toJSON() { return this; }}
          ]);
        })()"""
        try:
            self._eval(js, 6)
        except Exception:  # noqa: BLE001
            pass

    def _face_passed(self) -> bool:
        """核验是否已经过了：遮罩消失 或 已回到播放页（video 且时长>0）。"""
        try:
            if not self.page_face_required():
                return True
        except Exception:  # noqa: BLE001
            return True
        try:
            raw = self._eval(JS_FACE_STATE, 6)
            st = json.loads(raw) if raw else {}
            if st.get("visible", 0) < 1:
                return False                     # 遮罩后面藏着的 video 不算
            if st.get("paused") == 0 and float(st.get("t") or 0) > 0.5:
                return True                      # 真的在播了才算通过
        except Exception:  # noqa: BLE001
            pass
        return False

    def face_screenshot(self) -> str:
        """只截人脸/二维码区域；找不到就回退整页。"""
        try:
            raw = self._eval(JS_FACE_REGION, 8)
            if raw:
                rect = json.loads(raw)
                params = {"format": "png", "fromSurface": True, "clip": {
                    "x": rect["x"], "y": rect["y"],
                    "width": rect["width"], "height": rect["height"], "scale": 2}}
                r = self._call("Page.captureScreenshot", params, 15)
                data = (r.get("result") or {}).get("data") or ""
                if data:
                    log.info("人脸截图：已裁剪到 %.0fx%.0f 区域", rect["width"], rect["height"])
                    return data
        except Exception as exc:  # noqa: BLE001
            log.debug("裁剪截图失败: %s", exc)
        return self.screenshot_page()

    def _wait_human_scan(self, minutes: int) -> bool:
        """人工兜底：提示扫码，等遮罩消失（桥接层会推送页面截图）。"""
        log.warning("核验需要人工：请在手机学习通 App 完成（或扫码），完成后自动继续")
        deadline = time.time() + minutes * 60
        while time.time() < deadline:
            time.sleep(5)
            if self._face_passed():
                log.info("人工核验完成")
                return True
        return False

    def wait_face_clear(self, minutes: int = 10) -> bool:
        """等人脸核验完成：遮罩消失 就算通过。

        学习通的实人认证要在手机 App 里做，网页端只能等——所以这里轮询，
        而不是直接判失败（大学英语就是这种课）。
        """
        global FACE_PLAYER
        label = getattr(self, "label", "?")
        # 串行化：别的泳道正在做人脸时，这里排队等，避免同时操作同一个 Chrome
        log.info("核验[%s] 等待人脸锁…", label)
        with FACE_LOCK:
            log.info("核验[%s] 开始处理", label)
            FACE_PLAYER = self          # 记住是哪张标签页需要人脸，桥接层优先截它
            try:
                return self._wait_face_clear_locked(minutes)
            finally:
                log.info("核验[%s] 处理结束", label)

    def _wait_face_clear_locked(self, minutes: int) -> bool:
        global FACE_PLAYER
        FACE_PLAYER = self

        face_cfg = getattr(self.cfg, "face", None)

        # ---- 本轮已经核验过：直接重载页面确认，不再重复提交 ----
        global FACE_LAST_OK
        if FACE_LAST_OK and (time.time() - FACE_LAST_OK < 600):
            log.info("本轮已通过核验（%.0f 秒前），直接重载页面确认",
                     time.time() - FACE_LAST_OK)
            try:
                self._navigate(getattr(self, "_last_url", "") or "")
                time.sleep(3)
            except Exception:  # noqa: BLE001
                pass
            if self._face_passed():
                return True

        # ---- 优先：接口直接提交人脸（比假摄像头稳定，不依赖页面 DOM） ----
        hook = getattr(self, "face_hook", None)
        if hook is not None:
            log.info("检测到人脸，尝试接口提交…")
            try:
                import concurrent.futures as _cf

                with _cf.ThreadPoolExecutor(max_workers=1) as _pool:
                    _fut = _pool.submit(hook)
                    try:
                        ok = bool(_fut.result(timeout=20))
                    except _cf.TimeoutError:
                        ok = False
                        log.warning("人脸接口提交超时（>20s），改用假摄像头")
                if ok:
                    FACE_LAST_OK = time.time()
                    log.info("人脸接口提交成功，重新加载页面确认…")
                    try:
                        self._navigate(getattr(self, "_last_url", "") or "")
                        time.sleep(3)
                    except Exception:  # noqa: BLE001
                        pass
                    if self._face_passed():
                        log.info("核验已解除，继续播放")
                        return True
                    log.warning("提交成功但页面仍在核验页，稍后重试")
                    time.sleep(getattr(face_cfg, "retry_seconds", 8) if face_cfg else 8)
                # 平台要求 App 实人认证：网页手段一律无效，直接转扫码
                try:
                    from . import faceapi as _fa

                    if "app" in (_fa.LAST_REASON or "").lower():
                        log.warning("该课程要求 App 实人认证，先试移动端 H5")
                        if getattr(face_cfg, "h5_mobile", True) and self._try_h5_face():
                            return True
                        log.warning("H5 也不行，转人工扫码")
                        return self._wait_human_scan(minutes)
                except Exception:  # noqa: BLE001
                    pass
                log.warning("人脸接口提交未通过，改用假摄像头")
            except Exception as exc:  # noqa: BLE001
                log.warning("人脸接口提交异常: %s", exc)

        # ---- 自动核验：最多试 3 次，失败才转人工扫码 ----
        y4m = os.environ.get("SUPERSTAR_FACE_Y4M") or (getattr(face_cfg, "y4m", "") or "")
        if y4m and Path(y4m).exists() and getattr(face_cfg, "auto_click", True):
            log.info("检测到人脸，开始自动核验…")
            per_try = max(10, int(getattr(face_cfg, "wait_seconds", 20) or 20))
            for attempt in range(1, 4):
                try:
                    self._eval(JS_FACE_CONFIRM, 8)
                except Exception:  # noqa: BLE001
                    pass
                t_end = time.time() + per_try
                while time.time() < t_end:
                    time.sleep(2)
                    if self._face_passed():
                        log.info("自动核验成功")
                        return True
                log.info("自动核验失败（第 %d/3 次）", attempt)
            log.warning("自动核验三次均失败，尝试移动端 H5 摄像头核验")
            if getattr(face_cfg, "h5_mobile", True) and self._try_h5_face():
                return True
            log.warning("H5 也不行，转人工扫码")

        deadline = time.time() + minutes * 60
        ticks = 0
        while time.time() < deadline:
            if self._face_passed():
                return True
            time.sleep(5)
        return False

    def screenshot_page(self, full: bool = True) -> str:
        """整页截图（base64）。

        人脸/二维码经常在可视区外或需要滚动才画出来，所以默认
        captureBeyondViewport=True，把整页（含滚动区）一起截下来。
        """
        try:
            params = {"format": "png", "fromSurface": True}
            if full:
                params["captureBeyondViewport"] = True
            r = self._call("Page.captureScreenshot", params, 25)
            return (r.get("result", {}) or {}).get("data", "") or ""
        except Exception as exc:  # noqa: BLE001
            log.debug("整页截图失败: %s", exc)
            return ""

    def activate(self) -> None:
        """把本标签页切到前台。

        实测：后台标签页里“继续播放”没问题，但“开始一个新任务”会失败
        （video.play() 之后 currentTime 一直是 0，Runtime.evaluate 还会超时）。
        所以每个任务开始前先 bringToFront，启动后再让别的泳道抢焦点。
        """
        global LAST_ACTIVE
        LAST_ACTIVE = self
        try:
            self._send("Page.bringToFront")
            time.sleep(0.3)
        except Exception as exc:  # noqa: BLE001
            log.debug("切换到前台失败（忽略）: %s", exc)

    def _navigate(self, url: str) -> None:
        self._last_url = url
        self._send("Network.enable")
        self._send("Page.enable")
        self._send("Runtime.enable")
        self._grant_camera()
        self._send("Page.navigate", {"url": url})

    # ------------------------------------------------------------------ 跨域 frame ----
    def _call(self, method: str, params: dict | None = None, budget: float = 10.0) -> dict[str, Any]:
        self._ensure_ws()
        i = self._send(method, params)
        t0 = time.time()
        while time.time() - t0 < budget:
            try:
                self.ws.settimeout(1.2)
                raw = self.ws.recv()
            except Exception:  # noqa: BLE001
                continue
            if not raw:
                continue
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            if m.get("id") == i:
                return m
        return {}

    def frame_texts(self) -> list[tuple[str, str]]:
        """遍历所有 frame（含跨域 iframe），返回 [(url, innerText)]。"""
        tree = self._call("Page.getFrameTree", {}, 8).get("result", {}).get("frameTree", {})
        frames: list[dict[str, Any]] = []

        def collect(node: dict[str, Any]) -> None:
            frames.append(node.get("frame", {}))
            for ch in node.get("childFrames", []) or []:
                collect(ch)

        if tree:
            collect(tree)

        out: list[tuple[str, str]] = []
        for fr in frames:
            fid = fr.get("id")
            if not fid:
                continue
            ctx = self._call("Page.createIsolatedWorld", {"frameId": fid, "grantUniveralAccess": True}, 6)
            ctx_id = ctx.get("result", {}).get("executionContextId")
            if not ctx_id:
                continue
            r = self._call(
                "Runtime.evaluate",
                {
                    "contextId": ctx_id,
                    "expression": "(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,6000)",
                    "returnByValue": True,
                },
                10,
            )
            txt = r.get("result", {}).get("result", {}).get("value") or ""
            out.append((fr.get("url", ""), str(txt)))
        return out

    def eval_in_frame_containing(self, keyword: str, expr: str, url_keyword: str = "") -> str:
        """在「URL 含 url_keyword」或「innerText 含 keyword」的那个 frame 里执行表达式。"""
        tree = self._call("Page.getFrameTree", {}, 8).get("result", {}).get("frameTree", {})
        frames: list[dict[str, Any]] = []

        def collect(node: dict[str, Any]) -> None:
            frames.append(node.get("frame", {}))
            for ch in node.get("childFrames", []) or []:
                collect(ch)

        if tree:
            collect(tree)

        for fr in frames:
            fid = fr.get("id")
            url = fr.get("url", "") or ""
            if not fid:
                continue
            if url_keyword and url_keyword not in url:
                continue
            ctx = self._call("Page.createIsolatedWorld", {"frameId": fid, "grantUniveralAccess": True}, 6)
            ctx_id = ctx.get("result", {}).get("executionContextId")
            if not ctx_id:
                continue
            if keyword:
                probe = self._call(
                    "Runtime.evaluate",
                    {"contextId": ctx_id, "expression": "document.body?document.body.innerText.slice(0,3000):''",
                     "returnByValue": True},
                    8,
                )
                txt = str(probe.get("result", {}).get("result", {}).get("value") or "")
                if keyword not in txt:
                    continue
            r = self._call(
                "Runtime.evaluate",
                {"contextId": ctx_id, "expression": expr, "returnByValue": True, "awaitPromise": True},
                15,
            )
            val = r.get("result", {}).get("result", {}).get("value")
            if val is not None:
                return str(val)
        return ""

    def find_frame_ctx(self, url_keyword: str, timeout: float = 35.0) -> int | None:
        """按 URL 关键字找 frame，返回它的 executionContextId（可跨域执行 JS）。"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            tree = self._call("Page.getFrameTree", {}, 8).get("result", {}).get("frameTree", {})
            frames: list[dict[str, Any]] = []

            def collect(node: dict[str, Any]) -> None:
                frames.append(node.get("frame", {}))
                for ch in node.get("childFrames", []) or []:
                    collect(ch)

            if tree:
                collect(tree)
            for fr in frames:
                if url_keyword in (fr.get("url") or ""):
                    ctx = self._call(
                        "Page.createIsolatedWorld",
                        {"frameId": fr["id"], "grantUniveralAccess": True},
                        8,
                    )
                    cid = ctx.get("result", {}).get("executionContextId")
                    if cid:
                        log.debug("命中 frame: %s -> ctx %s", (fr.get("url") or "")[:90], cid)
                        return int(cid)
            time.sleep(2)
        return None

    def eval_in_ctx(self, ctx_id: int, expr: str, budget: float = 25.0) -> str:
        r = self._call(
            "Runtime.evaluate",
            {"contextId": ctx_id, "expression": expr, "returnByValue": True, "awaitPromise": True},
            budget,
        )
        return str(r.get("result", {}).get("result", {}).get("value") or "")

    def chapter_quiz_url(self) -> str:
        """当前页面里章节测验的真实作答地址（doHomeWorkNew，带 workAnswerId/enc）。"""
        tree = self._call("Page.getFrameTree", {}, 8).get("result", {}).get("frameTree", {})
        frames: list[dict[str, Any]] = []

        def collect(node: dict[str, Any]) -> None:
            frames.append(node.get("frame", {}))
            for ch in node.get("childFrames", []) or []:
                collect(ch)

        if tree:
            collect(tree)
        for fr in frames:
            u = fr.get("url") or ""
            if "doHomeWorkNew" in u or ("work/task" in u and "workId=" in u):
                return u
        return ""

    # ------------------------------------------------------------------ 播放 ----
    def play(
        self,
        study_url: str,
        duration: int,
        title: str = "",
        *,
        tab: str | None = None,
        show_progress: bool = True,
        rate_override: float | None = None,
        object_id: str = "",
        start_over: bool = False,
        focus_lock: Any = None,
    ) -> PlayResult:
        res = PlayResult(total=float(duration or 0))
        rate = max(1.0, min(64.0, float(rate_override or self.vcfg.playback_rate)))
        bar = _ProgressLine(show_progress)

        log.info("浏览器播放: %s  (时长 %ds, %sx)%s", title[:40], duration, rate, f" [标签 {tab}]" if tab else "")
        # 启动窗口持锁：后台标签页没法“开始”一个新任务（video.play() 后 currentTime 恒为 0），
        # 所以从导航到 video 就绪这段时间必须独占前台，其它泳道等一会儿再抢焦点。
        _held = False
        if focus_lock is not None:
            focus_lock.acquire()
            _held = True
        self.activate()      # 必须在拿到锁之后再切前台，否则导航时可能又被别的泳道抢走
        try:
            self._navigate(study_url)
            time.sleep(6)
            self.inline_captcha()
            self.dismiss_overlays()

            # 1) 等待 video 出现（1.5 秒一轮，readyState>=2 才算能播）
            #    并发时页面加载更慢，加载窗口相应放宽
            load_to = self.vcfg.load_timeout * (1.6 if self.cfg.video.concurrency > 1 else 1.0)
            t0 = time.time()
            found = False
            while time.time() - t0 < load_to:
                bar.update(f"  {'░' * 28}   0.0%  加载中…  {title[:28]}", ratio=0.0)
                time.sleep(1.5)
                state = self._read(play=True, rate=rate, target=object_id, seek0=start_over)
                vids = self._parse(state)
                # 卡住检测：有视频但进度/时长三轮不变 → 强制 play 一次
                _sig = (vids[0].get("d", 0), vids[0].get("t", 0)) if vids else None
                # 只认"有真实时长"的播放器；页面里的广告/占位 video 不算
                _real = [v for v in (vids or []) if float(v.get("d") or 0) > 0]
                if vids and not _real:
                    self._no_dur = getattr(self, "_no_dur", 0) + 1
                    if self._no_dur in (5, 15, 30):
                        log.info("页面有 %d 个 video 但都没有时长，等待播放器初始化…",
                                 len(vids))
                    time.sleep(0.5)
                    continue
                self._no_dur = 0
                # 空页/无 video 的自愈：连续几轮都拿不到视频就主动救一下
                if not vids:
                    self._empty = getattr(self, "_empty", 0) + 1
                    if self._empty in (4, 10, 18):
                        log.info("第 %d 轮仍没有 video，尝试恢复播放", self._empty)
                        self.force_play()
                    if self._empty == 24:
                        try:
                            log.info("仍未出现 video，重新打开本章页面")
                            self._navigate(getattr(self, "_last_url", "") or "")
                            time.sleep(3)
                        except Exception:  # noqa: BLE001
                            pass
                else:
                    self._empty = 0
                if _sig is not None and _sig == getattr(self, "_last_sig", None):
                    self._stall = getattr(self, "_stall", 0) + 1
                    if self._stall >= 3 and self._stall % 6 == 0:
                        log.info("播放停滞（%d 轮），尝试强制恢复", self._stall)
                        self.force_play()
                else:
                    self._stall = 0
                self._last_sig = _sig
                if not vids and self.page_face_required():
                    # 人脸核验：播放器会被遮罩挡住，video 元素永远不初始化。
                    # 这里停下来等你用手机学习通完成核验，完成后再继续。
                    log.warning("核验需要人工：请在手机学习通 App 完成（或扫码），完成后自动继续")
                    if self.wait_face_clear(minutes=10):
                        log.info("人脸核验已通过，继续加载视频")
                        time.sleep(2)
                        # 核验通过后播放器常处于"暂停 + 0 秒"：JS 播放 + 真实点击兜底
                        self.force_play()
                        t0 = time.time()          # 重新计时，别让人脸等待吃掉加载超时
                        continue
                    res.note = "人脸核验等待超时（10 分钟内未检测到完成），请手动完成后再跑"
                    log.warning(res.note)
                    bar.clear()
                    return res
                if vids and (
                    max(v.get("ready", 0) for v in vids) >= 2
                    or any((v.get("d") or 0) > 0 for v in vids)   # 有 duration 说明元数据已就绪
                ):
                    found = True
                    log.debug("video 就绪: %s", vids[0])
                    break
        finally:
            if _held:
                focus_lock.release()
                _held = False
        if not found:
            # 本节第一页可能默认显示 pptx/图片，video 元素要点了卡片才出现。
            # 这里再试一次：按标题/「视频」找目录项点开，然后重新等 20 秒。
            try:
                if self.page_blocked():
                    res.note = "页面被风控拦到验证页（需要先过验证码）"
                    log.warning(res.note)
                    bar.clear()
                    return res
                clicked = self._eval(JS_OPEN_VIDEO_CARD.replace("__TITLE__", json.dumps((title or "")[:24])), 8)
                if clicked:
                    log.info("视频页没出现 video，已点击视频卡片，重新等待加载（点击 %s 次）", clicked)
                    t1 = time.time()
                    while time.time() - t1 < 20:
                        time.sleep(1.5)
                        state = self._read(play=True, rate=rate, target=object_id, seek0=start_over)
                        vids = self._parse(state)
                        if vids and (max(v.get("ready", 0) for v in vids) >= 2
                                     or any((v.get("d") or 0) > 0 for v in vids)):
                            found = True
                            break
            except Exception as exc:  # noqa: BLE001
                log.debug("点击视频卡片失败: %s", exc)

        if not found:
            bar.clear()
            if self.page_face_required():
                res.note = "本课需要先在手机 APP 完成人脸采集，网页端无法继续"
            elif self.page_blocked():
                res.note = "页面被风控拦到验证页（需要先过验证码）"
            else:
                res.note = "页面里没找到 video（可能本节没有视频任务点或加载超时）"
            log.warning(res.note)
            return res

        # 2) 轮询播放进度
        #    deadline 只在「完全没进展」时推进：有进展就续命，防止降速后误判超时
        idle_grace = max(180.0, (res.total or 600) / max(1.0, rate) * 0.6 + 120)
        deadline = time.time() + idle_grace
        # [video] idle_timeout：连续这么久一点进度都没有就放弃，别一直挂着
        idle_limit = max(60.0, float(self.vcfg.idle_timeout or 240))
        last_progress = time.time()
        last_t = 0.0
        stalled = 0
        reloads = 0
        steps = 0          # 连续小步推进的次数（真播的特征）
        jumps = 0          # 一次跳很大（播放器恢复进度的特征）
        current_rate = rate
        while time.time() < deadline:
            if time.time() - last_progress > idle_limit:
                res.note = f"连续 {idle_limit:.0f}s 没有任何进度，放弃（[video] idle_timeout）"
                break
            state = self._read(play=True, rate=current_rate, target=object_id, seek0=start_over)
            vids = self._parse(state)
            if not vids:
                stalled += 1
                # 双路并发时播放器偶尔销毁重建 video 元素，先等它回来
                if stalled in (3, 8, 14):
                    log.debug("第 %d 次没找到 video，重新导航并等待", stalled)
                    try:
                        self._navigate(study_url)
                    except Exception:  # noqa: BLE001
                        pass
                    # 重新给它一个加载窗口
                    for _ in range(8):
                        time.sleep(2)
                        if self._parse(self._read(play=True, rate=current_rate, target=object_id, seek0=start_over)):
                            stalled = 0
                            break
                    if stalled and self.page_blocked():
                        res.note = "页面被风控拦到验证页（需要先过验证码）"
                        break
                    continue
                time.sleep(3)
                if stalled > 20:
                    res.note = "video 元素消失（重试 20 次仍无）"
                    break
                continue

            cur = max(v["t"] for v in vids)
            mx = max(v.get("max", v["t"]) for v in vids)
            ended = any(v.get("ended") for v in vids)
            dur = max((v["d"] or 0) for v in vids) or res.total
            res.total = dur or res.total
            res.played = mx

            # 完成判定用「历史最大进度」和 ended 事件，不依赖当前帧
            if ended or (dur > 0 and mx >= max(1.0, dur - 3)):
                # 重播场景：如果播放器把进度恢复到结尾，几秒钟就能"播完"，
                # 这种"完成"是假的，服务端也不会记新进度 —— 直接判无效。
                # 判据：真播是一路小步推进（steps 多、jumps 0）；
                #       恢复进度是一次大跳变（jumps>=1，或 steps 少得可怜）。
                if start_over and dur > 60 and (jumps > 0 or steps < 5):
                    res.note = (
                        f"重播没有真正从 0 播放（正常推进 {steps} 次、跳变 {jumps} 次），"
                        "播放器把进度恢复到了结尾，本次判定无效"
                    )
                    res.ok = False
                    log.warning(res.note)
                    break
                res.ok = True
                res.note = f"播放完成 {mx:.0f}/{dur:.0f}s @{current_rate}x"
                # 关键：不要立刻 pause。页面每 ~40s 上报一次，结束时还会补发一条
                # playingTime=duration 的收尾上报；一 pause 就把这条掐掉了，
                # 服务端只停留在上一个 40s 节点 → isPassed 永远是 false。
                time.sleep(8)
                log.debug("等待页面收尾上报完成")
                break

            if mx <= last_t + 0.2:
                stalled += 1
            else:
                delta = mx - last_t
                if delta > 120:
                    jumps += 1
                else:
                    steps += 1
                stalled = 0
                last_t = mx
                last_progress = time.time()
                # 有进展就重置空闲计时，慢一点也让它跑完
                deadline = time.time() + idle_grace

            # 倍速太高导致缓冲跟不上 → 自动降一半，降速后给缓冲一点时间
            if stalled >= 3 and current_rate > 2:
                current_rate = max(2.0, current_rate / 2)
                stalled = 0
                log.warning("进度停滞，倍速自动降到 %sx 等缓冲", current_rate)
                time.sleep(6)
                continue
            if stalled >= 6 and current_rate > 1.25:
                current_rate = max(1.25, current_rate / 2)
                stalled = 0
                log.warning("仍然停滞，倍速降到 %sx", current_rate)
                time.sleep(8)
                continue

            # 只有 video 元素彻底没了才重载（重载会丢未上报的进度）
            if stalled >= 25 and reloads < 1:
                reloads += 1
                res.note = f"长时间无进展（{cur:.0f}s），重载一次"
                log.warning(res.note)
                self._navigate(study_url)
                stalled = 0
                time.sleep(10)
            time.sleep(2)
            bar.update(_render_bar(mx, dur, current_rate, title), ratio=(mx / dur) if dur else 0.0)

        bar.clear()
        if _held:
            focus_lock.release()
        if not res.ok:
            res.note = res.note or f"未播完，停在 {res.played:.0f}/{res.total:.0f}s"
        log.info("播放结束: %s", res.note)
        # 停掉播放，避免下一节还在响
        self._eval("(()=>{function w(d){try{d.querySelectorAll('video').forEach(v=>{try{v.pause()}catch(e){}});d.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&w(f.contentDocument)}catch(e){}})}catch(e){}}w(document);return 1})()", 3)
        return res

    def _read(self, play: bool, rate: float, target: str = "", seek0: bool = False) -> str:
        expr = (JS_WALK if play else JS_STATE).replace("__RATE__", str(rate))
        if "__TARGET__" in expr:
            expr = expr.replace("__TARGET__", json.dumps(target or ""))
        if "__SEEK0__" in expr:
            expr = expr.replace("__SEEK0__", "true" if seek0 else "false")
        return self._eval(expr, budget=8)

    # ------------------------------------------------------------------ 文档 ----
    # ---------------------------------------------------------- 页面内验证码 ----
    _ZC_PRESENT = ("(()=>{const t=document.querySelector('.zc_table');"
                   "return (t && t.offsetParent!==null) ? '1' : '';})()")
    _ZC_RECT = ("(()=>{const t=document.querySelector('.zc_table'); if(!t) return '';"
                "const img=t.querySelector('img'); if(!img) return '';"
                "const r=img.getBoundingClientRect();"
                "return JSON.stringify({x:Math.round(r.left+(window.scrollX||0)),"
                "y:Math.round(r.top+(window.scrollY||0)),"
                "w:Math.round(r.width),h:Math.round(r.height)});})()")

    def _zc_present(self) -> bool:
        return str(self._eval(self._ZC_PRESENT, 6)).strip() == "1"

    def _zc_shot(self) -> str:
        raw = self._eval(self._ZC_RECT, 8)
        try:
            rect = json.loads(raw) if raw else {}
        except ValueError:
            rect = {}
        w, h = int(rect.get("w", 0)), int(rect.get("h", 0))
        if w < 20 or h < 10:
            return ""
        r = self._call("Page.captureScreenshot", {"format": "png", "clip": {
            "x": max(0, int(rect.get("x", 0))), "y": max(0, int(rect.get("y", 0))),
            "width": min(600, w), "height": min(300, h), "scale": 2}}, 20)
        return str((r.get("result") or {}).get("data", ""))

    def _zc_fill(self, code: str) -> bool:
        js = r"""(()=>{
          const t=document.querySelector('.zc_table');
          if(!t) return '';
          const inp=t.querySelector('input');
          const btn=[...t.querySelectorAll('a,button,input[type=button],span')]
            .find(b=>/^(确定|确认|提交)$/.test((b.innerText||b.value||'').trim()));
          if(!inp || !btn) return '';
          inp.value=__CODE__;
          inp.setAttribute('value', __CODE__);
          try{ inp.dispatchEvent(new Event('input',{bubbles:true})); }catch(e){}
          try{ inp.dispatchEvent(new Event('change',{bubbles:true})); }catch(e){}
          btn.click();
          return '1';
        })()""".replace("__CODE__", json.dumps(code))
        return str(self._eval(js, 10)).strip() == "1"

    def _zc_refresh(self) -> bool:
        js = r"""(()=>{
          const t=document.querySelector('.zc_table');
          if(!t) return '';
          const hit=[...t.querySelectorAll('a,span,img,button,div')]
            .find(e=>/看不清|换一张|刷新/.test(((e.innerText||'')+(e.title||'')).trim()));
          if(!hit) return '';
          try{ hit.click(); return '1'; }catch(e){ return ''; }
        })()"""
        return str(self._eval(js, 8)).strip() == "1"

    def inline_captcha(self, max_auto: int = 3) -> bool:
        """处理章节页里的「请输入验证码」弹窗（.zc_table）。

        这个弹窗不点掉，卡片 iframe 就不会加载：找 video、点课件、滚动全在空页面上做，
        表现就是「视频没找到 / 文档读了但不计数 / 任务点一直剩 1 个」。

        流程：截图 -> 本地 OCR -> 填入 -> 确定 -> 复查弹窗是否消失。
        失败会点「看不清」换图重试 max_auto 次；仍然不行才转人工（带超时）。
        """
        if not self._zc_present():
            return False

        for attempt in range(1, max_auto + 1):
            shot = self._zc_shot()
            code = ""
            if shot:
                try:
                    from .ocr import get_ocr

                    raw = get_ocr(True).recognize(shot) or ""
                    code = "".join(ch for ch in raw if ch.isalnum())[:6]
                except Exception as exc:  # noqa: BLE001
                    log.debug("页面验证码 OCR 失败: %s", exc)
            if code and self._zc_fill(code):
                time.sleep(3)
                if not self._zc_present():
                    log.info("页面验证码已通过（第 %d/%d 次）", attempt, max_auto)
                    return True
                log.warning("页面验证码 %s 未被接受（第 %d/%d 次）", code, attempt, max_auto)
            else:
                log.warning("页面验证码识别失败（第 %d/%d 次）", attempt, max_auto)
            # 换一张图再试：不换图的话识别率再高也没用
            if not self._zc_refresh():
                time.sleep(2)

        # ---- 自动失败 -> 人工兜底（带 120 秒超时，不会挂死）----
        shot = self._zc_shot()
        if not shot:
            log.warning("页面验证码拿不到图，跳过")
            return False
        try:
            from .captcha import _normalize_code, _prompt_manual, _save_and_open

            p = _save_and_open(base64.b64decode(shot))
            code, _timed_out = _prompt_manual(p, 1, 120)
        except Exception as exc:  # noqa: BLE001
            log.warning("页面验证码人工输入失败: %s", exc)
            return False
        clean = _normalize_code(code)
        if len(clean) < 3:
            log.warning("没有输入页面验证码，跳过")
            return False
        if self._zc_fill(clean):
            time.sleep(3)
            if not self._zc_present():
                log.info("页面验证码（手动）已通过")
                return True
        log.warning("页面验证码 %s 未被接受", clean)
        return False

    def find_quiz_url(self, study_url: str, max_tabs: int = 6, focus_lock: Any = None) -> str:
        """在章节页里翻卡片页（c1/c2/…），找出章节测验的 doHomeWorkNew 地址。

        为什么要翻页：一个知识点的卡片分好几页，视频在第一页，
        章节测验常常在第二页，而 `knowledge/cards` 的 mArg 里只给当前页的附件，
        所以光看接口永远发现不了它。
        """
        try:
            self._navigate(study_url)
        except Exception as exc:  # noqa: BLE001
            log.warning("打开章节页失败: %s", exc)
            return ""
        time.sleep(12)
        self.inline_captcha()
        self.dismiss_overlays()
        self.stop_media()      # 章节页里的视频别跟着自动播，省带宽也避免被限速

        url = self.chapter_quiz_url()
        if url:
            log.debug("首屏就有测验: %s", url[:80])
            return url
        for idx in range(1, max_tabs + 1):
            clicked = self._eval(
                "(()=>{const e=document.querySelector('.c%d');"
                "if(!e) return '0'; try{ e.click(); return '1'; }catch(x){ return '0'; }})()" % idx,
                8,
            )
            if str(clicked).strip() != "1":
                continue
            time.sleep(4)
            self.dismiss_overlays()
            url = self.chapter_quiz_url()
            log.debug("点 .c%d 后 quiz=%r", idx, (url or "")[:80])
            if url:
                log.info("第 %d 页发现章节测验", idx)
                return url
        log.debug("翻了 %d 页都没找到测验", max_tabs)
        return ""

    def dismiss_overlays(self) -> int:
        """点掉「继续学习 / 去学习 / 我知道了」这类挡在前面的弹窗。

        学习通经常在进入章节时弹一个「继续学习」框，不点它卡片 iframe 不会加载，
        后面的找 video / 点课件 / 滚动就全在空页面上做，任务点自然永远不算完成。
        """
        js = r"""(()=>{
          const want=['继续学习','去学习','我知道了','知道了','确定','开始学习'];
          let n=0;
          const nodes=[...document.querySelectorAll('a,button,input[type=button],div,span')];
          for(const e of nodes){
            if(n>=3) break;
            try{
              const t=(e.innerText||e.value||'').replace(/\s+/g,'').trim();
              if(!t || t.length>6) continue;
              if(want.indexOf(t)<0) continue;
              if(e.offsetParent===null && e.tagName!=='INPUT') continue;
              e.click(); n++;
            }catch(x){}
          }
          return n;
        })()"""
        try:
            n = int(str(self._eval(js, 8)).strip() or 0)
        except ValueError:
            n = 0
        if n:
            log.info("关闭挡路弹窗: %d 个", n)
        return n

    def open_card(self, keyword: str, object_id: str = "") -> int:
        """点开指定的课件卡片（图片课件 / PPT / PDF）。

        为什么需要：一个章节里可能挂好几张图片课件，read_document 只是打开章节页
        再滚动，滚的永远是「当前显示的那一张」。不按名字点开，其它几张永远不算完成。
        """
        kw = (keyword or "").strip()
        oid = (object_id or "").strip()
        if not kw and not oid:
            return 0
        js = r"""(()=>{
          const kw=__KW__, oid=__OID__;
          let clicked=0;
          function norm(s){ return (s||'').replace(/\s+/g,' ').trim(); }
          function walk(doc, depth){
            if(depth>5) return;
            try{
              const nodes=[...doc.querySelectorAll('a,li,span,div,dd,p')];
              // 由内向外找：先命中文本最短的那个（最接近卡片名字的节点）
              const hits=nodes.filter(e=>{
                const t=norm(e.innerText);
                const d=(e.getAttribute('data')||'')+' '+(e.getAttribute('onclick')||'');
                const byName = kw && t && t.indexOf(kw)>=0 && t.length <= kw.length+18;
                const byObj = oid && d.indexOf(oid)>=0;
                return byName || byObj;
              }).sort((a,b)=>norm(a.innerText).length-norm(b.innerText).length);
              for(const e of hits){
                if(clicked>=3) break;
                try{ e.click(); clicked++; }catch(x){}
              }
              doc.querySelectorAll('iframe').forEach(f=>{
                try{ if(f.contentDocument) walk(f.contentDocument, depth+1); }catch(e){}
              });
            }catch(e){}
          }
          walk(document,0);
          return clicked;
        })()""".replace("__KW__", json.dumps(kw)).replace("__OID__", json.dumps(oid))
        try:
            n = int(str(self._eval(js, 10)).strip() or 0)
        except ValueError:
            n = 0
        log.info("点开课件卡片《%s》: %d 次", (kw or oid)[:24], n)
        return n

    def read_document(self, study_url: str, seconds: int = 60, title: str = "",
                      card_name: str = "", object_id: str = "", focus_lock: Any = None) -> PlayResult:
        """打开文档/课件任务点并模拟阅读：切卡片 + 滚到底 + 翻到最后一页。

        学习通的课件要「看到底」才算完成，所以这里会一直往下滚直到触底，
        再在底部停留一会儿让页面把进度上报上去。
        """
        res = PlayResult(total=float(seconds))
        log.info("浏览器阅读: %s (停留 %ds)", title[:40], seconds)
        _held = False
        if focus_lock is not None:
            focus_lock.acquire()
            _held = True
        self.activate()
        # 同一章节的多份课件复用当前标签页：省掉一次导航 + 10 秒等待
        if self._last_url == study_url:
            log.debug("文档：页面未变，复用当前标签页")
            self.dismiss_overlays()
        else:
            self._navigate(study_url)
            time.sleep(10)
            self.inline_captcha()
            self.dismiss_overlays()
        time.sleep(2)
        # 先按名字/objectId 精确点开这一张卡片；点不到再退回「点所有像卡片的标签」
        hit = self.open_card(card_name or title, object_id) if (card_name or object_id or title) else 0
        if not hit:
            clicked = self._eval(JS_OPEN_DOC, 6)
            log.debug("文档卡片点击次数: %s", clicked)
        time.sleep(4)
        self.stop_media()
        if _held:
            focus_lock.release()

        t0 = time.time()
        bottom_hits = 0
        while time.time() - t0 < seconds:
            raw = self._eval(JS_SCROLL, 10)
            info: dict[str, Any] = {}
            try:
                info = json.loads(raw) if raw else {}
            except ValueError:
                info = {}
            if info.get("atBottom"):
                bottom_hits += 1
            log.debug("滚动: %s", info)
            # 触底后多滚几次，确保最后一页真的加载并上报
            time.sleep(3 if bottom_hits < 2 else 6)

        res.ok = True
        res.played = round(time.time() - t0, 1)
        res.note = f"文档停留 {res.played:.0f}s，已滚动 {bottom_hits} 次触底"
        log.info("文档结束: %s", res.note)
        return res

    # ------------------------------------------------------------------ 作答/提交 ----
    def force_fill_all(self) -> dict[str, int]:
        """兜底：把页面上所有"没选中任何选项"的题目，点上第一个选项。

        为什么需要：AI 给了答案（达标）但 DOM 匹配失败时，页面上就是空题，
        提交后这题必 0 分。兜底至少不会留白。
        """
        try:
            raw = self._eval(JS_FORCE_FILL, 15)
            return json.loads(raw) if raw else {"scanned": 0, "fixed": 0}
        except Exception as exc:  # noqa: BLE001
            log.debug("兜底补选失败: %s", exc)
            return {"scanned": 0, "fixed": 0}

    def fill_answers(self, pairs: list[dict[str, Any]], ctx: int | None = None) -> dict[str, Any]:
        """按 [{qid, letters}] 在当前页面点选答案，返回逐题结果。

        ctx 非空时在指定 frame 里执行（章节测验在 doHomeWorkNew iframe 内）。
        """
        if not pairs:
            return {"filled": 0, "details": []}
        js = JS_FILL.replace("__PAIRS__", json.dumps(pairs, ensure_ascii=False))
        raw = self.eval_in_ctx(ctx, js, 25) if ctx else self._eval(js, 25)
        try:
            out = json.loads(raw) if raw else {"filled": 0, "details": []}
        except ValueError:
            out = {"filled": 0, "details": []}
        log.info("填写答案: %s 题成功", out.get("filled"))
        return out if isinstance(out, dict) else {"filled": 0, "details": []}

    def open_text_editors(self, qids: list[str], ctx: int | None = None) -> int:
        """点开「填写答案」，让 UEditor 和隐藏 input#answer{qid} 真正创建出来。"""
        if not qids:
            return 0
        js = """(()=>{
          const qids=__QIDS__;
          let n=0;
          qids.forEach(qid=>{
            const q=document.getElementById('question'+qid)
                   || document.querySelector('.TiMu[data="'+qid+'"]')
                   || document.querySelector('.questionLi[data="'+qid+'"]')
                   || document.querySelector('[data="'+qid+'"]');
            if(!q) return;
            let btn=null;
            q.querySelectorAll('a,button,span,div').forEach(b=>{
              const t=(b.innerText||'').replace(/\\s+/g,'').trim();
              if(!btn && t && t.length<12 && /填写答案|单击此处|开始作答|作答/.test(t)) btn=b;
            });
            if(btn){ try{ btn.click(); n++; }catch(e){} }
          });
          return n;
        })()"""
        js = js.replace("__QIDS__", json.dumps(qids, ensure_ascii=False))
        raw = self.eval_in_ctx(ctx, js, 15) if ctx else self._eval(js, 15)
        try:
            n = int(str(raw).strip() or 0)
        except ValueError:
            n = 0
        log.info("点开作答框: %d 个", n)
        return n

    def fill_text_answers(self, pairs: list[dict[str, Any]], ctx: int | None = None) -> dict[str, Any]:
        """填空题 / 简答题：往 UEditor 富文本框里写文本。

        pairs: [{"qid": "...", "values": ["第一空答案", "第二空答案"]}]
        ctx 非空时在指定 frame 里执行。
        优先用 UEditor 官方 API，再退到实例数组，最后直接写 iframe body。
        """
        if not pairs:
            return {"filled": 0, "details": []}
        js = """(()=>{
          const pairs=__PAIRS__;
          const details=[];
          let filled=0;

          function setOne(ed, text){
            const edId=ed.id||'';
            // 1) 官方 API：UE.getEditor
            try{
              if(window.UE && typeof window.UE.getEditor==='function' && edId){
                const inst=window.UE.getEditor(edId);
                if(inst && typeof inst.setContent==='function'){
                  inst.setContent(text);
                  try{ inst.fireEvent && inst.fireEvent('contentchange'); }catch(e){}
                  return 'UE';
                }
              }
            }catch(e){}
            // 2) 全局实例数组
            try{
              const arr=window.UEDITOR_INSTANCES;
              if(arr && arr.length){
                for(let i=0;i<arr.length;i++){
                  const ins=arr[i];
                  if(ins && ins.container && ins.container.id===edId && ins.setContent){
                    ins.setContent(text);
                    return 'instances';
                  }
                }
              }
            }catch(e){}
            // 3) 直接写 iframe body。这里不调 sync()：
            //    sync 会把编辑器内部（可能为空的）数据反写回 input，
            //    反而把下面刚设好的答案冲掉。
            try{
              const f=ed.querySelector('iframe');
              if(f && f.contentDocument && f.contentDocument.body){
                f.contentDocument.body.innerHTML=text;
                return 'iframe';
              }
            }catch(e){}
            return '';
          }

          pairs.forEach(p=>{
            const qid=String(p.qid);
            const values=(p.values||[]).map(v=>String(v));
            const q=document.getElementById('question'+qid)
                   || document.querySelector('.TiMu[data="'+qid+'"]')
                   || document.querySelector('.questionLi[data="'+qid+'"]')
                   || document.querySelector('[data="'+qid+'"]');
            if(!q){ details.push({qid:qid, ok:false, reason:'题目节点没找到'}); return; }
            const editors=[...q.querySelectorAll('.edui-editor')];
            if(!editors.length){ details.push({qid:qid, ok:false, reason:'没有找到富文本框'}); return; }
            let done=0;
            editors.forEach((ed,i)=>{
              const text=values.length===1 ? values[0] : (values[i]!==undefined?values[i]:'');
              if(text===undefined || text==='') return;
              const via=setOne(ed, text);
              if(via) done++;
            });
            if(done>0) filled++;
            // 系统是用 input#answer{qid} 判断「是否已作答」的，
            // 光写 UEditor 不算，必须把文本同步进去。
            try{
              const inp=document.getElementById('answer'+qid);
              if(inp){
                inp.value = values.join('|||');
                inp.setAttribute('value', inp.value);
                try{ inp.dispatchEvent(new Event('input',{bubbles:true})); }catch(e){}
                try{ inp.dispatchEvent(new Event('change',{bubbles:true})); }catch(e){}
              }
            }catch(e){}
            details.push({qid:qid, ok:done>0, editors:editors.length, written:done});
          });
          return JSON.stringify({filled:filled, details:details});
        })()"""
        js = js.replace("__PAIRS__", json.dumps(pairs, ensure_ascii=False))
        raw = self.eval_in_ctx(ctx, js, 30) if ctx else self._eval(js, 30)
        try:
            out = json.loads(raw) if raw else {"filled": 0, "details": []}
        except ValueError:
            out = {"filled": 0, "details": []}
        log.info("填写文本答案: %s 题", out.get("filled"))
        return out if isinstance(out, dict) else {"filled": 0, "details": []}

    def save_draft_page(self, ctx: int | None = None) -> dict[str, Any]:
        """点「暂时保存」，把答案存成草稿。不点这个，服务端什么都不会留。"""
        ev = (lambda expr, budget: self.eval_in_ctx(ctx, expr, budget)) if ctx else self._eval
        js = """(()=>{
          const cands=[...document.querySelectorAll('a,button,input[type=button]')];
          let hit=cands.find(b=>{
            const oc=(b.getAttribute('onclick')||'');
            return /noSubmit/.test(oc);
          });
          if(!hit) hit=cands.find(b=>/^(暂时保存|保存|暂存)$/.test((b.innerText||b.value||'').trim()));
          if(!hit) return JSON.stringify({ok:false, reason:'没有保存按钮'});
          hit.click();
          return JSON.stringify({ok:true, text:(hit.innerText||hit.value||'').trim(),
                                 onclick:(hit.getAttribute('onclick')||'').slice(0,40)});
        })()"""
        raw = ev(js, 15)
        log.info("暂时保存: %s", raw)
        result: dict[str, Any] = {"clicked": raw, "saved": '"ok":true' in str(raw)}
        time.sleep(3)
        # 保存后可能有「确定」提示
        confirm_js = """(()=>{
          const cands=[...document.querySelectorAll('a,button,input[type=button],.jb_btn,.bluebtn,.pop_bnt_blue')];
          const hit=cands.find(b=>{
            const oc=(b.getAttribute('onclick')||'');
            if(/btnBlueSubmit/.test(oc)) return false;
            return /^(确定|确认|是)$/.test((b.innerText||b.value||'').trim());
          });
          if(!hit) return JSON.stringify({ok:false});
          hit.click();
          return JSON.stringify({ok:true, text:(hit.innerText||b.value||'').trim()});
        })()"""
        raw2 = ev(confirm_js, 12)
        result["confirmed"] = '"ok":true' in str(raw2)
        log.info("保存确认: %s", raw2)
        time.sleep(2)
        return result

    def submit_page(self, confirm: bool = True, wait: float = 3.0, ctx: int | None = None) -> dict[str, Any]:
        """点「提交」。confirm=True 时把后续「确定」弹窗也点掉。ctx 非空时在指定 frame 内执行。"""
        ev = (lambda expr, budget: self.eval_in_ctx(ctx, expr, budget)) if ctx else self._eval
        click_js = """(()=>{
          const cands=[...document.querySelectorAll('a,button,input[type=button]')];
          const hit=cands.find(b=>/^(提交|提交作业|交卷|保存并提交)$/.test((b.innerText||b.value||'').trim()))
                 || cands.find(b=>(b.className||'').toString().includes('completeBtn'));
          if(!hit) return JSON.stringify({ok:false, reason:'没有提交按钮'});
          hit.click();
          return JSON.stringify({ok:true, text:(hit.innerText||hit.value||'').trim()});
        })()"""
        raw = ev(click_js, 15)
        log.info("点击提交: %s", raw)
        result: dict[str, Any] = {"clicked": raw, "confirmed": False}
        if not confirm:
            return result

        time.sleep(wait)
        # 提交后的弹窗是「您还有未做完的单选题，确认提交吗？[提交][取消]」，
        # 按钮文案是「提交」不是「确定」。早先按「确定」全局找，会点到页面上
        # 隐藏的验证码按钮 verifyCode()，看起来点了却没提交。
        confirm_js = """(()=>{
          const isMain=b=>/submitValidate|btnBlueSubmit/.test(b.getAttribute('onclick')||'');
          // 学习通的弹窗是分开的：popWord 放文案、popBottom 放按钮，
          // 所以要把弹窗所有可见容器合起来找。
          const boxes=[...document.querySelectorAll('[class*=popBottom],[class*=popBox],[class*=popSetDiv],[class*=layer],.jb_btn')]
            .filter(e=>e.offsetParent!==null);
          for(const box of boxes){
            const btn=[...box.querySelectorAll('a,button,input[type=button]')].find(b=>{
              const t=(b.innerText||b.value||'').trim();
              return /^(提交|确定|确认|是)$/.test(t) && !isMain(b);
            });
            if(btn){
              btn.click();
              return JSON.stringify({ok:true, text:(btn.innerText||btn.value||'').trim(),
                                     onclick:(btn.getAttribute('onclick')||'').slice(0,40), via:'box'});
            }
          }
          // 回退：全局找，排除主提交和验证码按钮
          const cands=[...document.querySelectorAll('a,button,input[type=button],.jb_btn,.bluebtn,.pop_bnt_blue,.layui-layer-btn0')];
          const hit=cands.find(b=>{
            const t=(b.innerText||b.value||'').trim();
            const oc=(b.getAttribute('onclick')||'');
            if(isMain(b) || /verifyCode|workVerifyCode/.test(oc)) return false;
            return /^(确定|确认|是|提交|继续提交)$/.test(t);
          });
          if(!hit) return JSON.stringify({ok:false, reason:'没有确认按钮'});
          hit.click();
          return JSON.stringify({ok:true, text:(hit.innerText||hit.value||'').trim(), via:'global'});
        })()"""
        raw2 = ev(confirm_js, 15)
        # 弹窗常挂在父窗口，frame 里找不到就到顶层再试一次
        if '"ok":false' in str(raw2) and ctx:
            raw2 = self._eval(confirm_js, 15)
        result["confirmed"] = '"ok":true' in str(raw2)
        log.info("确认弹窗: %s", raw2)
        time.sleep(2)
        return result

    def page_text(self, limit: int = 300) -> str:
        raw = self._eval("(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,%d)" % limit, 12)
        return str(raw or "")

    def page_blocked(self) -> bool:
        """当前页面是不是风控/验证页（区别「真没视频」和「被拦住」）。

        这两种情况的处理完全不同：没视频要跳过，被拦要过验证码。
        以前一律报「没找到 video」，日志会把风控误读成课程没视频。
        """
        txt = self.page_text(800)
        return any(
            k in txt
            for k in ("验证码", "安全验证", "操作异常", "请完成验证", "antispider", "滑动验证")
        )

    def page_face_required(self) -> bool:
        """当前页面是不是「人脸采集」拦截页。

        有的课强制人脸核验，网页端只会显示一个二维码让你去 APP 采集，
        这种页面里永远不会有 video / 题目，必须单独报出来，
        否则日志里就是含糊的「没找到 video / 没找到题目」。
        """
        txt = self.page_text(600)
        return any(k in txt for k in ("人脸信息采集", "人脸采集", "人脸识别", "请使用手机APP"))

    def open_work_card(self, work_id: str) -> int:
        """在章节页里点开测验卡片（有些页面不会自动加载 doHomeWorkNew）。

        返回点击次数；0 表示没找到可点的卡片。
        """
        if not work_id:
            return 0
        js = """(()=>{
          const wid=__WID__;
          let n=0;
          document.querySelectorAll('iframe').forEach(f=>{
            const d=(f.getAttribute('data')||'').replace(/&amp;/g,'&');
            if(d.indexOf(wid)>=0){
              const box=f.closest('[onclick]')||f.parentElement||f;
              try{ box.click(); n++; }catch(e){}
              try{ f.click(); n++; }catch(e){}
            }
          });
          document.querySelectorAll('[onclick*="'+wid+'"],[data*="'+wid+'"]').forEach(e=>{
            try{ e.click(); n++; }catch(x){}
          });
          if(!n){
            document.querySelectorAll('.tabtags span,.posCatalog_select,li,a').forEach(e=>{
              const t=(e.innerText||'').replace(/\\s+/g,'').trim();
              if(/^(章节测验|测验|考试|测试|Exam)$/i.test(t)){ try{ e.click(); n++; }catch(x){} }
            });
          }
          return n;
        })()""".replace("__WID__", json.dumps(str(work_id)))
        try:
            n = int(str(self._eval(js, 8)).strip() or 0)
        except ValueError:
            n = 0
        log.info("点测验卡片: %d 次", n)
        return n

    def list_homeworks(self, course_entry_url: str) -> list[dict[str, Any]]:
        """打开课程主页 → 点「作业」→ 从 work/list iframe 里提取作业条目。"""
        log.info("打开作业板块…")
        self._navigate(course_entry_url)
        time.sleep(14)
        self._eval(
            "(()=>{const a=[...document.querySelectorAll('li,a')]"
            ".filter(e=>/^作业$/.test((e.innerText||'').trim()));"
            "if(a[0])a[0].click();return a.length})()",
            6,
        )
        time.sleep(10)

        js = """(()=>{
          const out=[];
          const seen=new Set();
          // 作业条目：<li onclick="goTask(this)" data="...workId=xxx&answerId=yyy&enc=zzz">
          document.querySelectorAll('li[data],div[data],a[data]').forEach(e=>{
            const d=(e.getAttribute('data')||'').replace(/&amp;/g,'&');
            if(!/workId=\\d+/.test(d)) return;
            const mw=d.match(/workId=(\\d+)/);
            const ma=d.match(/answerId=(\\d+)/);
            const wid=mw?mw[1]:'';
            if(!wid || seen.has(wid)) return;
            seen.add(wid);
            let txt=(e.innerText||'').replace(/\\s+/g,' ').trim();
            if(!txt){
              const lb=e.getAttribute('aria-label')||'';
              txt=lb.replace(/\\s+/g,' ').trim();
            }
            out.push({wid:wid, aid:ma?ma[1]:'', url:d, txt:txt.slice(0,180)});
          });
          return JSON.stringify(out.slice(0,60));
        })()"""
        raw = self.eval_in_frame_containing("作业", js, url_keyword="work/list")
        items: list[dict[str, Any]] = []
        try:
            data = json.loads(raw) if raw else []
            if isinstance(data, list):
                for it in data:
                    if isinstance(it, dict):
                        items.append(
                            {
                                "work_id": str(it.get("wid") or ""),
                                "answer_id": str(it.get("aid") or ""),
                                "url": str(it.get("url") or ""),
                                "text": str(it.get("txt") or ""),
                            }
                        )
        except ValueError:
            pass
        log.info("作业条目 %d 条", len(items))
        return items

    def extract_work(self, study_url: str) -> dict[str, Any]:
        """打开 study 页并进入测验卡片，把题目 DOM 抓成结构化数据。"""
        self._navigate(study_url)
        time.sleep(14)
        self._eval(
            "(()=>{document.querySelectorAll('.tabtags span,.posCatalog_select').forEach((e,i)=>{if(i<3)e.click()});return 1})()",
            5,
        )
        time.sleep(5)
        raw = self._eval(JS_WORK_PICK, 20)
        try:
            data = json.loads(raw) if raw else {"n": 0}
        except ValueError:
            data = {"n": 0}
        if not isinstance(data, dict):
            data = {"n": 0}
        log.info("页面提取到 %s 道题", data.get("n"))
        return data

    # ------------------------------------------------------------------ 截图 ----
    def screenshot_question(self, index: int) -> str:
        """精确截取第 index 道题（按 iframe 层级递归算绝对坐标）。

        整屏截图会把相邻题一起截进来，OCR 会把别的题的选项读成本题答案，
        所以这里用 clip 精确裁到题目边界。
        """
        pick = """(async()=>{
          let best=null, bestN=0;
          function walk(doc, depth){
            if(depth>5) return;
            try{
              const t=doc.querySelectorAll('.TiMu');
              if(t.length>bestN){ bestN=t.length; best=doc; }
              doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
            }catch(e){}
          }
          walk(document,0);
          if(!best) return '';
          const el=[...best.querySelectorAll('.TiMu')][__IDX__];
          if(!el) return '';
          try{ el.scrollIntoView({block:'start'}); }catch(e){}

          // 题图常是懒加载：先滚进视口，等 img.complete 或 3 秒超时
          const imgs=[...el.querySelectorAll('img')];
          if(imgs.length){
            await Promise.all(imgs.map(im=>{
              if(im.complete && im.naturalWidth>0) return 1;
              return new Promise(res=>{
                let done=false;
                const fin=()=>{ if(!done){ done=true; res(1);} };
                im.addEventListener('load', fin, {once:true});
                im.addEventListener('error', fin, {once:true});
                setTimeout(fin, 3000);
              });
            }));
          }
          await new Promise(r=>setTimeout(r, 250));

          // 递归把 iframe 偏移累加到顶层视口坐标
          function absRect(node){
            const r=node.getBoundingClientRect();
            let x=r.left, y=r.top, w=node.ownerDocument.defaultView;
            let guard=0;
            while(w && guard++<8){
              try{
                const fe=w.frameElement;
                if(!fe) break;
                const fr=fe.getBoundingClientRect();
                x+=fr.left; y+=fr.top;
                w=w.parent;
              }catch(e){ break; }
            }
            // 关键：取最外层窗口的滚动量，不是当前 iframe 的
            let root=node.ownerDocument.defaultView;
            let g2=0;
            while(root && root.parent && root.parent!==root && g2++<8){
              try{ root=root.parent; }catch(e){ break; }
            }
            let sx=0, sy=0;
            try{ sx=root.scrollX||0; sy=root.scrollY||0; }catch(e){}
            return {x:x+sx, y:y+sy, w:r.width, h:r.height};
          }

          const a=absRect(el);
          return JSON.stringify({x:Math.round(a.x), y:Math.round(a.y),
                                 w:Math.round(a.w), h:Math.round(a.h)});
        })()"""
        raw = self._eval(pick.replace("__IDX__", str(index)), 10)
        if not raw:
            log.debug("第 %d 题定位失败", index + 1)
            return ""
        try:
            rect = json.loads(raw)
        except ValueError:
            return ""
        w = int(rect.get("w", 0))
        h = int(rect.get("h", 0))
        if w < 30 or h < 20:
            return ""
        resp = self._call(
            "Page.captureScreenshot",
            {
                "format": "png",
                "clip": {
                    "x": max(0, int(rect.get("x", 0))),
                    "y": max(0, int(rect.get("y", 0))),
                    "width": min(2400, w),
                    "height": min(6000, h),
                    # 2 倍分辨率：1 倍时 font-cxsecret 的小字 OCR 会把「午夜」读成「午嶦」，
                    # 2 倍下噪点消失，题干和选项都能读干净
                    "scale": 2,
                },
            },
            25,
        )
        data = resp.get("result", {}).get("data", "")
        if data:
            log.debug("第 %d 题裁剪截图 %dx%d %d KB", index + 1, w, h, len(data) // 1024)
        return str(data)

    def click_submit(self, confirm_times: int = 2) -> bool:
        js_first = """(()=>{
          let hit=0;
          function walk(doc, depth){
            if(depth>5) return;
            try{
              doc.querySelectorAll('a,button,input[type=button]').forEach(b=>{
                const t=(b.innerText||b.value||'').trim();
                if(/^提交$|^提交作业$|^交卷$/.test(t)){ try{ b.click(); hit++; }catch(e){} }
              });
              doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
            }catch(e){}
          }
          walk(document,0);
          return hit;
        })()"""
        js_ok = """(()=>{
          let hit=0;
          function walk(doc, depth){
            if(depth>5) return;
            try{
              doc.querySelectorAll('a,button,input[type=button]').forEach(b=>{
                const t=(b.innerText||b.value||'').trim();
                if(/^(确定|确认|是|提交)$/.test(t)){ try{ b.click(); hit++; }catch(e){} }
              });
              doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
            }catch(e){}
          }
          walk(document,0);
          return hit;
        })()"""
        n = self._eval(js_first, 6)
        log.info("点击提交: %s", n)
        time.sleep(2)
        for _ in range(max(0, confirm_times)):
            m = self._eval(js_ok, 5)
            log.debug("确认弹窗点击: %s", m)
            time.sleep(1.5)
        return bool(n)

    @staticmethod
    def _parse(state: str) -> list[dict[str, Any]]:
        if not state:
            return []
        try:
            data = json.loads(state)
        except ValueError:
            return []
        if not isinstance(data, list):
            return []
        out: list[dict[str, Any]] = []
        for d in data:
            if not isinstance(d, dict):
                continue
            try:
                out.append(
                    {
                        "t": float(d.get("t") or 0),
                        "d": float(d.get("d") or 0),
                        "max": float(d.get("max") or d.get("t") or 0),
                        "ended": bool(d.get("ended")),
                        "paused": bool(d.get("paused")),
                        "ready": int(d.get("r") or 0),
                        "from_zero": bool(d.get("fz")),
                        "seek_tries": int(d.get("st") or 0),
                    }
                )
            except (TypeError, ValueError):
                continue
        return out


def random_wait(lo: float, hi: float) -> None:
    time.sleep(random.uniform(max(0.0, lo), max(lo + 0.1, hi)))
