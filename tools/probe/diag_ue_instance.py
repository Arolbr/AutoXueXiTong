"""找章节测验里的 UEditor 实例，看怎么才能让系统认「已作答」。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265655217:156224686")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[1]

try:
    player = get_player(cfg, api)
    player._navigate(api.study_url(course, ch))
    time.sleep(18)
    ctx = player.find_frame_ctx("doHomeWorkNew", timeout=25)
    print("ctx:", ctx)
    if not ctx:
        sys.exit(1)

    diag = player.eval_in_ctx(ctx, """(()=>{
      const out={
        hasUE: typeof window.UE,
        ueGetEditor: (window.UE && typeof window.UE.getEditor),
        instances: (window.UEDITOR_INSTANCES||[]).length,
        editorIds: [...document.querySelectorAll('.edui-editor')].map(e=>e.id),
        containers: [...document.querySelectorAll('.edui-editor')].map(e=>{
          const f=e.querySelector('iframe');
          return {id:e.id, hasIframe:!!f, iframeId:f?f.id:''};
        }),
        instInfo: []
      };
      (window.UEDITOR_INSTANCES||[]).forEach((ins,i)=>{
        out.instInfo.push({
          i: i,
          containerId: ins.container? (ins.container.id||ins.container.getAttribute('id')||'') : '',
          hasSetContent: typeof ins.setContent,
          hasSync: typeof ins.sync,
          hasGetContent: typeof ins.getContent
        });
      });
      // 隐藏的答案存储
      out.hiddenInputs=[...document.querySelectorAll('input[type=hidden],textarea')]
        .map(e=>({id:e.id,name:e.name,val:(e.value||'').slice(0,40)}))
        .filter(x=>/answer|content|val/i.test(x.id+''+x.name)).slice(0,10);
      return JSON.stringify(out);
    })()""", 20)
    print(json.dumps(json.loads(diag) if diag else {}, ensure_ascii=False, indent=1)[:1800])
finally:
    close_player()
