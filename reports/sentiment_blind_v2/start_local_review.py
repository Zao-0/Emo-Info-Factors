"""Start the full run on a Windows desktop and request the API key in a masked local dialog."""
import json
import os
import sys
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox
from pathlib import Path
from datetime import datetime, timezone
from contextlib import redirect_stdout, redirect_stderr

import deepseek_review as review

HERE = Path(__file__).resolve().parent
STATE = HERE / "runs" / review.MODEL
TITLE = "FinML - DeepSeek 盲评续跑（32,768 token）"
OUTPUT_LIMIT = 32768

def status(phase):
    tmp=STATE / f"launcher.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(dict(pid=os.getpid(), phase=phase, max_tokens=OUTPUT_LIMIT, updated_utc=datetime.now(timezone.utc).isoformat())), encoding="utf-8")
    tmp.replace(STATE / "launcher.json")

def local_key():
    if os.environ.get("DASHSCOPE_API_KEY", "").strip():
        key = review.get_key()
        status("running")
        return key
    root=tk.Tk()
    root.title(TITLE)
    root.resizable(False,False)
    frame=ttk.Frame(root,padding=20);frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="输入阿里云百炼 API Key",font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w")
    ttk.Label(frame,text="北京地域　deepseek-v4.1-flash-1017\n每条输出上限 32,768 token。只评缺失样本，保留所有已保存评分。\n密钥只在当前进程内使用，不写入文件。真实调用按阿里云账户规则计费。",justify="left").pack(anchor="w",pady=(8,10))
    field=ttk.Entry(frame,width=65,show="*");field.pack(fill="x")
    buttons=ttk.Frame(frame);buttons.pack(anchor="e",pady=(14,0))
    result=[]
    def accept(*_):
        value=field.get().strip()
        if not value or not value.isascii() or any(not 33 <= ord(c) <= 126 for c in value):
            messagebox.showerror("API Key", "请输入有效的百炼 API Key。",parent=root);return
        result.append(value);field.delete(0,"end");root.destroy()
    ttk.Button(buttons,text="取消",command=root.destroy).pack(side="left",padx=5)
    ttk.Button(buttons,text="继续盲评",command=accept).pack(side="left")
    root.protocol("WM_DELETE_WINDOW",root.destroy);root.bind("<Return>",accept);root.bind("<Escape>",lambda e: root.destroy())
    root.update_idletasks()
    x=max(0,(root.winfo_screenwidth()-root.winfo_reqwidth())//2);y=max(0,(root.winfo_screenheight()-root.winfo_reqheight())//3)
    root.geometry(f"+{x}+{y}");root.deiconify();root.lift()
    root.attributes("-topmost",True);root.after(1000,lambda:root.attributes("-topmost",False))
    field.focus_force();root.after(50,lambda:status("waiting_for_key"));root.mainloop()
    if not result: raise KeyboardInterrupt
    status("running")
    return result.pop()

def main():
    STATE.mkdir(parents=True,exist_ok=True)
    with (STATE / "runner.log").open("a",encoding="utf-8",buffering=1) as log, redirect_stdout(log), redirect_stderr(log):
        print(datetime.now().astimezone().isoformat(), "启动盲评，max_tokens=32768，已保存的评分将跳过。",flush=True)
        try:
            args=review.parser().parse_args(["--max-tokens", str(OUTPUT_LIMIT),"--timeout","900"])
            rc=review.run(args, key_reader=local_key)
        except KeyboardInterrupt:
            status("cancelled");return 130
        except (review.ReviewError, OSError, ValueError, tk.TclError) as e:
            print("未完成：",str(e),flush=True);status("failed");return 1
        status("complete" if rc==0 else "incomplete")
        return rc

if __name__=="__main__":
    sys.exit(main())
