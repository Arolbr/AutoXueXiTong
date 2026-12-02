"""前端 JS 离线自测：语法检查 + 题干清洗 / 判断题归一 / 选项抽取 单元测试。

为什么要单独测这个：
    答题准不准，第一步取决于「题干和选项抽得对不对」。
    旧的选项抽取用 `.answerBg,[class*=option]` 并集，容器和字母 span 会各命中一次，
    解析出 ('A','数量性') ('B','A') ('B','总体性') 这种脏数据——AI 再强也答不对。
    这里用极简 DOM 替身把那段逻辑单独跑一遍，防止回退。

用法: python tools/selftest_js.py     （需要 node 在 PATH 里）
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from superstar.browser import (  # noqa: E402
    JS_FILL,
    JS_SCROLL,
    JS_UTIL,
    JS_WALK,
    JS_WORK_PICK,
)

# ---------------------------------------------------------------- 极简 DOM ----
HARNESS = r"""
class El {
  constructor(tag, attrs, text, children){
    this.tag=tag||'div';
    this.attrs=attrs||{};
    this.text=text||'';
    this.children=children||[];
    this.parent=null;
    for(const c of this.children) c.parent=this;
  }
  getAttribute(k){ return (k in this.attrs)? this.attrs[k] : null; }
  get innerText(){ return this.text; }
  _all(){ const out=[]; const walk=n=>{ for(const c of n.children){ out.push(c); walk(c); } }; walk(this); return out; }
  querySelectorAll(sel){ return this._all().filter(e=>matches(e, sel)); }
  querySelector(sel){ const r=this.querySelectorAll(sel); return r.length?r[0]:null; }
}
function matchSimple(el, s){
  const m=s.match(/^([a-zA-Z0-9]*)(?:\.([\w-]+))?(?:\[([\w-]+)\])?$/);
  if(!m) return false;
  const tag=m[1], cls=m[2], attr=m[3];
  if(tag && el.tag.toLowerCase()!==tag.toLowerCase()) return false;
  if(cls && !(el.attrs.class||'').split(/\s+/).includes(cls)) return false;
  if(attr && !(attr in el.attrs)) return false;
  return true;
}
function matches(el, sel){
  return sel.split(',').map(x=>x.trim()).filter(Boolean).some(one=>{
    const parts=one.split(/\s+/);
    if(!matchSimple(el, parts[parts.length-1])) return false;
    let p=el.parent;
    for(let i=parts.length-2;i>=0;i--){
      let hit=false;
      while(p){ if(matchSimple(p, parts[i])){ hit=true; p=p.parent; break; } p=p.parent; }
      if(!hit) return false;
    }
    return true;
  });
}
function E(tag, attrs, text, children){ return new El(tag, attrs, text, children); }
"""

# ---------------------------------------------------------------- 用例 ----
TESTS = r"""
let FAIL=0;
function check(name, cond, extra){
  if(cond) console.log('  ok   '+name);
  else { FAIL++; console.log('  FAIL '+name+'   '+(extra===undefined?'':JSON.stringify(extra))); }
}

console.log('== 1. judgeValue（判断题归一）==');
check('对', judgeValue('对')==='正确', judgeValue('对'));
check('√', judgeValue('√')==='正确');
check('正确', judgeValue('正确')==='正确');
check('错', judgeValue('错')==='错误');
check('×', judgeValue('×')==='错误');
check('A. 对', judgeValue('A. 对')==='正确', judgeValue('A. 对'));
check('B、错', judgeValue('B、错')==='错误', judgeValue('B、错'));
check('TRUE', judgeValue('TRUE')==='正确');
check('空串', judgeValue('')==='');
check('无关文本', judgeValue('统计整理')==='');

console.log('== 2. cleanStem（卷头 / 整卷污染）==');
const header='作业暂时保存提交(选修）项目一作业题量：5满分：100作答时间：10-1312:00 至12-1315:50';
const q1=header+'一.填空题(20分)一.填空题(共1题，20分)1.(填空题）变动成本法于20世纪30年代起源于美国，最初用于企业内部管理。';
const st1=splitType(cleanStem(q1));
check('切掉卷头', st1.stem.indexOf('变动成本法')===0, st1.stem);
check('题型=填空题', st1.type==='填空题', st1.type);
check('卷头判为 junk', headerJunk(cleanStem(header))===true, cleanStem(header));
const paper='1.(填空题）X。二.判断题（40分）2.(判断题)Y';
check('整卷截断', splitType(cleanStem(paper)).stem==='X。', splitType(cleanStem(paper)).stem);
const q3='1.(单选题, 20分) 下列统计工作过程中，属于统计工作的中间环节的是（ ）';
const st3=splitType(cleanStem(q3));
check('单选题型', st3.type==='单选题', st3.type);
check('单选题干', st3.stem.indexOf('下列统计工作过程中')===0, st3.stem);
check('bracket 带分值', (st3.bracket||'').indexOf('20分')>=0, st3.bracket);

// 答案回顾页：题干带「我的答案：」，类型括号是「【简答题]】」这种畸形写法
const review='2. 【简答题]】请简述WAMP环境的组成，我的答案：WAMP由Windows、Apache组成。正确答案：略';
const st6=splitType(cleanStem(review));
check('回顾页题型', st6.type==='简答题', st6.type);
check('回顾页题干截断', st6.stem==='请简述WAMP环境的组成，', st6.stem);

console.log('== 3. optPairs（旧实现在这翻车）==');
function bg(letter, text){
  const span=E('span', {'data':letter}, letter, []);
  return E('div', {'class':'answerBg'}, letter+text, [span]);
}
const qEl=E('div', {'class':'questionLi'}, '', [bg('A','数量性'), bg('B','总体性'), bg('C','具体性'), bg('D','差异性')]);
const pairs=optPairs(qEl);
check('4 个选项（不是 8 条脏数据）', pairs.length===4, pairs);
check('字母 A-D', pairs.map(p=>p.k).join('')==='ABCD', pairs.map(p=>p.k));
check('文本干净', pairs[0].v==='数量性', pairs[0].v);
check('无字母垃圾', pairs.every(p=>p.v.length>1), pairs);

const ul=E('ul', {'class':'mark_letter'}, '', [E('li', {}, 'A、对', []), E('li', {}, 'B、错', [])]);
const qEl2=E('div', {'class':'questionLi'}, '', [ul]);
const pairs2=optPairs(qEl2);
check('mark_letter 两项', pairs2.length===2, pairs2);
check('mark_letter 字母', pairs2.map(p=>p.k).join('')==='AB', pairs2.map(p=>p.k));
check('mark_letter 文本', pairs2[0].v==='对', pairs2[0].v);

// 判断题的真实结构：span.num_option 的 data 是 true/false，字母在 span 文本里
function judgeBg(letter, val, flag){
  return E('div', {'class':'clearfix answerBg'}, letter+' '+val, [
    E('span', {'class':'num_option fl', 'data':flag}, letter, []),
    E('div', {'class':'fl answer_p'}, val, []),
  ]);
}
const qJudge=E('div', {'class':'questionLi'}, '', [judgeBg('A','对','true'), judgeBg('B','错','false')]);
const pj=optPairs(qJudge);
check('判断题 2 个选项', pj.length===2, pj);
check('判断题字母 A/B（不是 T/F）', pj.map(p=>p.k).join('')==='AB', pj.map(p=>p.k));
check('判断题文本 对/错', pj[0].v==='对' && pj[1].v==='错', pj);
const jb=qJudge.querySelectorAll('.answerBg');
check('对 -> 正确', judgeValue(_textOf(jb[0]))==='正确', _textOf(jb[0]));
check('错 -> 错误', judgeValue(_textOf(jb[1]))==='错误', _textOf(jb[1]));

// 章节测验的真实结构：ul.Zy_ulTop > li，字母在 input[value]，文本在 a.after
function quizLi(letter, text){
  return E('li', {'class':'font-cxsecret before-after'}, letter+' '+text, [
    E('label', {'class':'fl before'}, letter, [E('input', {'value':letter}, '', [])]),
    E('a', {'class':'fl after'}, text, []),
  ]);
}
const qQuiz=E('div', {'class':'TiMu singleQuesId'}, '', [
  E('ul', {'class':'Zy_ulTop w-top fl'}, '', [quizLi('A','北约'), quizLi('B','华约'), quizLi('C','联合国'), quizLi('D','欧盟')]),
]);
const pq=optPairs(qQuiz);
check('章测 4 个选项', pq.length===4, pq);
// 判断题：ul.Zy_ulBottom > li，文本 对/错，input value 是 true/false
function judgeLi(text, flag){
  return E('li', {'class':''}, text, [
    E('label', {'class':''}, text, [E('b', {'class':''}, text, []), E('input', {'value':flag}, '', [])]),
  ]);
}
const qj=E('div', {'class':'TiMu singleQuesId'}, '', [
  E('ul', {'class':'Zy_ulBottom clearfix'}, '', [judgeLi('对','true'), judgeLi('错','false')]),
]);
const pjq=optPairs(qj);
check('章测判断题 2 项', pjq.length===2, pjq);
check('章测判断题文本', pjq[0].v==='对' && pjq[1].v==='错', pjq);
check('章测字母 A-D', pq.map(p=>p.k).join('')==='ABCD', pq.map(p=>p.k));
check('章测文本', pq[0].v==='北约' && pq[2].v==='联合国', pq);

console.log('== 4. stemOf（优先非卷头候选）==');const qel=E('div', {'class':'questionLi'}, header+'1.(单选题) 下列哪个是 Python 关键字？',
             [E('div', {'class':'Zy_TItle'}, header, [])]);
const st4=stemOf(qel);
check('跳过卷头取真题干', st4.stem.indexOf('下列哪个')===0, st4);

// 容器里混着选项文字：题干要在第一个选项处截断
const qel2=E('div', {'class':'questionLi'}, '1.(单选题) 下列正确的是 A、甲 B、乙',
              [E('div', {'class':'answerBg'}, 'A甲', [E('span', {'data':'A'}, 'A', [])]),
               E('div', {'class':'answerBg'}, 'B乙', [E('span', {'data':'B'}, 'B', [])])]);
const st5=stemOf(qel2);
check('stemOf 取到题干', st5.stem.indexOf('下列正确的是')===0, st5);
const pairs5=optPairs(qel2);
const stem5=cutAtFirstOption(st5.stem, pairs5);
check('题干不含选项正文', stem5.indexOf('甲')<0, stem5);

console.log('');
console.log('失败项: '+FAIL);
process.exit(FAIL?1:0);
"""


def node_check(code: str, tag: str) -> int:
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / f"{tag}.js"
        p.write_text(code, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            print(f"  FAIL {tag} 语法: {r.stderr.strip()[:400]}")
        return r.returncode


def node_run(code: str, tag: str) -> int:
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / f"{tag}.js"
        p.write_text(code, encoding="utf-8")
        r = subprocess.run(["node", str(p)], capture_output=True, text=True, encoding="utf-8")
        if r.stdout:
            print(r.stdout, end="")
        if r.returncode:
            print(r.stderr.strip()[-1200:])
        return r.returncode


def main() -> int:
    try:
        subprocess.run(["node", "-v"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        print("跳过：没找到 node，无法跑 JS 单测")
        return 0

    print("== 0. 语法检查 ==")
    bad = 0
    for name, code in (
        ("JS_UTIL", JS_UTIL),
        ("JS_WALK", JS_WALK),
        ("JS_SCROLL", JS_SCROLL),
        ("JS_WORK_PICK", JS_WORK_PICK),
        ("JS_FILL", JS_FILL),
    ):
        rc = node_check(code, name)
        bad += 1 if rc else 0
        print(f"  {'ok  ' if not rc else 'FAIL'} {name}")

    print()
    rc = node_run(HARNESS + JS_UTIL + TESTS, "unit")

    # 页面内验证码（.zc_table）的 JS 是写在方法里的，这里用桩把字符串捞出来做语法检查
    print("\n== 5. 页面验证码 JS 语法 ==")
    from types import SimpleNamespace

    from superstar.browser import VideoPlayer

    fake_cfg = SimpleNamespace(video=SimpleNamespace(port=1, profile_dir=Path(".")))
    p = VideoPlayer(fake_cfg, {})
    captured: list[str] = []
    p._eval = lambda js, budget=0: (captured.append(js), "")[1]
    p._call = lambda *a, **k: {}
    p._zc_present()
    p._zc_shot()
    p._zc_fill("AB12")
    p._zc_refresh()
    for i, js in enumerate(captured):
        r = node_check(js, f"zc{i}")
        bad += 1 if r else 0
        print(f"  {'ok  ' if not r else 'FAIL'} zc{i}")

    return 1 if (bad or rc) else 0


if __name__ == "__main__":
    sys.exit(main())
