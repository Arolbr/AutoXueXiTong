"""通过 remote frida 枚举 face SDK 的运行时符号。"""
from __future__ import annotations

import sys
import time

import frida

REMOTE = "127.0.0.1:1234"
APP = "com.chaoxing.mobile"

JS = r"""
function log(m){ send({t:'log', m:String(m)}); }

function scan(){
  var names = ['libCrwLiveDetect.so','libCrwDLiveDetect.so','libCrwSpoof_dazzl.so','libCrwFastFaceDetect.so','libcx_face_yuv.so','libFaceDetectJni.so'];
  var any = false;
  names.forEach(function(n){
    var m = Process.findModuleByName(n);
    if(!m){ log('[未加载] ' + n); return; }
    any = true;
    log('[已加载] ' + n + '  base=' + m.base + '  size=' + m.size);
    try{
      var exps = m.enumerateExports();
      log('  导出 ' + exps.length + ' 个');
      exps.forEach(function(e){
        if(/Rwms|Predict|Live|Spoof|Face/i.test(e.name)) log('    EXP ' + e.name + ' @ ' + e.address);
      });
    }catch(err){ log('  导出枚举失败 ' + err); }
    try{
      var syms = m.enumerateSymbols();
      if(syms.length) log('  符号 ' + syms.length + ' 个');
      syms.forEach(function(s){
        if(/Rwms|Predict/i.test(s.name)) log('    SYM ' + s.name + ' @ ' + s.address);
      });
    }catch(err){}
  });
  if(!any) log('四个 so 都还没加载，继续等…');
  return any;
}

var tries = 0;
var timer = setInterval(function(){
  tries++;
  if(scan() || tries >= 10){
    clearInterval(timer);
    log('扫描结束（轮次 ' + tries + '）');
    if(Java.available){
      Java.perform(function(){
        try{
          var found = [];
          Java.enumerateLoadedClasses({
            onMatch: function(cn){
              if(/(face|Face|live|Live|crw|Crw|FaceDetect)/.test(cn) && /chaoxing|crw|face/i.test(cn)) found.push(cn);
            },
            onComplete: function(){ log('人脸相关类 ' + found.length + ' 个: ' + JSON.stringify(found.slice(0,30))); }
          });
        }catch(e){ log('类枚举失败 ' + e); }
      });
    }
  }
}, 2000);
"""


def main() -> None:
    mgr = frida.get_device_manager()
    dev = mgr.add_remote_device(REMOTE)
    procs = [p for p in dev.enumerate_processes() if "chaoxing" in p.name.lower()]
    print("学习通进程:", [(p.pid, p.name) for p in procs])
    if not procs:
        print("APP 没在运行")
        return
    # 选主进程（名字带点的）
    target = next((p for p in procs if "." in p.name), procs[0])
    print(f"附加 pid={target.pid} ({target.name})")
    session = dev.attach(target.pid)
    script = session.create_script(JS)

    def on_msg(msg, data):
        if msg.get("type") == "send":
            print(msg["payload"].get("m"), flush=True)
        elif msg.get("type") == "error":
            print("ERR:", msg.get("description"), flush=True)

    script.on("message", on_msg)
    script.load()
    time.sleep(26)
    try:
        session.detach()
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    main()
