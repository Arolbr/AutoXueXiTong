"""枚举 libCrwLiveDetect.so 运行时的导出符号，找 RwmsLiveDetector_* 的地址。"""
import sys
import time

import frida

APP = "com.chaoxing.mobile"

JS = r"""
function log(m){ send({t:'log', m:String(m)}); }

setTimeout(function(){
  var names = ['libCrwLiveDetect.so','libCrwDLiveDetect.so','libCrwSpoof_dazzl.so','libCrwFastFaceDetect.so'];
  names.forEach(function(n){
    var m = Process.findModuleByName(n);
    if(!m){ log('[未加载] ' + n); return; }
    log('[已加载] ' + n + ' base=' + m.base + ' size=' + m.size);
    try{
      var exps = m.enumerateExports();
      log('  导出 ' + exps.length + ' 个');
      exps.forEach(function(e){
        if(/Rwms|Live|Face|Spoof|Predict|Init/i.test(e.name)){
          log('    ' + e.type + ' ' + e.name + ' @ ' + e.address);
        }
      });
      // 也找一下 symbols（有些加固只留 dynsym）
      var syms = m.enumerateSymbols();
      log('  符号 ' + syms.length + ' 个');
      syms.forEach(function(s){
        if(/Rwms/i.test(s.name)) log('    sym ' + s.name + ' @ ' + s.address);
      });
    }catch(err){ log('  枚举失败: ' + err); }
  });
  // 顺便看看 JNI 里跟人脸有关的类
  if(Java.available){
    Java.perform(function(){
      try{
        var found = [];
        Java.enumerateLoadedClasses({
          onMatch: function(cn){
            if(/face|Face|live|Live|crw|Crw/i.test(cn) && /chaoxing|star/i.test(cn)) found.push(cn);
          },
          onComplete: function(){ log('人脸相关类: ' + JSON.stringify(found.slice(0,40))); }
        });
      }catch(e){ log('类枚举失败: ' + e); }
    });
  }
}, 3000);
"""


def main() -> None:
    dev = frida.get_usb_device(timeout=10)
    print("设备:", dev)
    try:
        pid = dev.get_process(APP).pid
        print(f"附加到 {APP} (pid={pid})")
        session = dev.attach(pid)
    except Exception:  # noqa: BLE001
        print(f"{APP} 未运行，启动它")
        pid = dev.spawn([APP])
        session = dev.attach(pid)
        print(f"已启动 pid={pid}，等 6 秒让 so 加载")
        dev.resume(pid)
        time.sleep(6)

    script = session.create_script(JS)

    def on_msg(msg, data):
        if msg.get("type") == "send":
            p = msg["payload"]
            print(p.get("m"), flush=True)
        elif msg.get("type") == "error":
            print("ERR:", msg.get("description"), flush=True)

    script.on("message", on_msg)
    print("脚本加载中…", flush=True)
    script.load()
    time.sleep(12)
    try:
        session.detach()
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    main()
