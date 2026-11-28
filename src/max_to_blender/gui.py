import json
from dataclasses import asdict
import logging
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from . import __version__
from .paths import state_root, load_settings, write_json
from .queue_model import QueueStore, ACTIVE, TERMINAL, LABELS
from . import runner
from . import diagnostics, installation

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    Root = TkinterDnD.Tk
except ImportError:
    Root = tk.Tk
    DND_FILES = None

class App:
    def __init__(self, root, storage=None, smoke=False):
        self.root=root
        self.storage=Path(storage) if storage else state_root()
        self.storage.mkdir(parents=True,exist_ok=True)
        self.logger=logging.getLogger('max_to_blender')
        try:
            self.settings=load_settings(self.storage)
        except (ValueError,OSError,TypeError):
            self.logger.exception('SETTINGS_LOAD_FAILED')
            from .paths import defaults
            self.settings=defaults()
            damaged=self.storage/('settings.invalid-'+time.strftime('%Y%m%d-%H%M%S')+'.json')
            (self.storage/'settings.json').rename(damaged)
            messagebox.showwarning('设置读取失败',f'原文件已保留为 {damaged}，将重新检测软件。',parent=root)
        self.scan_result={}
        self.scanning=False
        self.diagnostic_window=None
        self.store=QueueStore(self.storage/'queue.json')
        try:
            self.store.load()
        except (ValueError,OSError,TypeError) as error:
            self.logger.exception('QUEUE_LOAD_FAILED')
            # Preserve invalid data for diagnosis instead of overwriting it silently.
            damaged=self.store.path.with_name('queue.invalid-'+time.strftime('%Y%m%d-%H%M%S')+'.json')
            if self.store.path.exists():
                self.store.path.rename(damaged)
            messagebox.showwarning('队列读取失败',f'{error}\n原队列已保留为 {damaged}',parent=root)
        self.events=queue.Queue()
        self.active=None
        self.cancel_event=None
        self.running=False
        self.closing=False
        self.photo=None
        self.last_preview=''
        self.root.title(f'Max → Blender · 转换队列 {__version__}')
        self.root.geometry('1230x800')
        self.root.minsize(980,650)
        self.root.configure(bg='#F3F5F8')
        self._style()
        self._build()
        self.root.protocol('WM_DELETE_WINDOW',self.close)
        if DND_FILES:
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind('<<Drop>>',lambda e:self.add_paths(self.root.tk.splitlist(e.data)))
        self.refresh()
        self.root.after(120,self.poll)
        self.root.after(1000,self.tick)
        if not smoke:self.root.after(250,self.scan_programs)

    def _style(self):
        s=ttk.Style(self.root); s.theme_use('clam')
        s.configure('.',font=('Microsoft YaHei UI',10),background='#F3F5F8',foreground='#253349')
        s.configure('TButton',padding=(12,7),background='#FFFFFF',borderwidth=1)
        s.map('TButton',background=[('active','#E8EEF8')])
        s.configure('Accent.TButton',background='#2563EB',foreground='white',borderwidth=0)
        s.map('Accent.TButton',background=[('active','#1D4ED8'),('disabled','#94A3B8')])
        s.configure('Treeview',rowheight=37,background='white',fieldbackground='white',borderwidth=0)
        s.configure('Treeview.Heading',background='#E9EEF5',padding=(8,9),font=('Microsoft YaHei UI',10,'bold'))
        s.map('Treeview',background=[('selected','#DBEAFE')],foreground=[('selected','#123C78')])
        s.configure('Title.TLabel',font=('Microsoft YaHei UI',22,'bold'))
        s.configure('Muted.TLabel',foreground='#68778D')
        s.configure('Card.TFrame',background='white')

    def _build(self):
        page=ttk.Frame(self.root,padding=22); page.pack(fill='both',expand=True)
        top=ttk.Frame(page); top.pack(fill='x')
        ttk.Label(top,text='Max → Blender',style='Title.TLabel').pack(side='left')
        ttk.Label(top,text='批量转换队列',style='Muted.TLabel').pack(side='left',padx=18,pady=8)
        ttk.Button(top,text='⚙ 设置',command=self.preferences).pack(side='right')
        ttk.Button(top,text='测试 / 日志',command=self.diagnostics_panel).pack(side='right',padx=8)
        ttk.Label(page,text='将文件或文件夹拖到窗口中 · 默认保存到 .max 旁边 · 完成后不会自动打开 Blender',style='Muted.TLabel').pack(anchor='w',pady=(8,16))
        tools=ttk.Frame(page); tools.pack(fill='x',pady=(0,10))
        ttk.Button(tools,text='＋ 添加文件',command=self.add_files).pack(side='left',padx=(0,6))
        ttk.Button(tools,text='＋ 添加文件夹',command=self.add_folder).pack(side='left',padx=6)
        ttk.Button(tools,text='粘贴多个路径',command=self.paste_paths).pack(side='left',padx=6)
        self.recursive=tk.BooleanVar(value=self.settings.get('recursive',False))
        ttk.Checkbutton(tools,text='包含子文件夹',variable=self.recursive,command=self.save_recursive).pack(side='left',padx=14)
        self.start_button=ttk.Button(tools,text='▶ 开始队列',style='Accent.TButton',command=self.start)
        self.start_button.pack(side='right',padx=(6,0))
        self.pause_button=ttk.Button(tools,text='停止队列',command=self.pause)
        self.pause_button.pack(side='right',padx=6)
        body=ttk.Panedwindow(page,orient='horizontal'); body.pack(fill='both',expand=True)
        left=ttk.Frame(body); right=ttk.Frame(body,padding=(16,0,0,0))
        body.add(left,weight=4); body.add(right,weight=2)
        table=ttk.Frame(left); table.pack(fill='both',expand=True)
        self.tree=ttk.Treeview(table,columns=('name','status','time','warning','result','folder'),show='headings',selectmode='extended')
        for name,title,width in [('name','模型 / 文件夹',250),('status','状态',130),('time','耗时',70),('warning','警告',50),('result','结果',85),('folder','文件夹',70)]:
            self.tree.heading(name,text=title)
            self.tree.column(name,width=width,minwidth=45,stretch=name=='name',anchor='w' if name=='name' else 'center')
        self.tree.grid(row=0,column=0,sticky='nsew')
        scrollbar=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview); scrollbar.grid(row=0,column=1,sticky='ns')
        xbar=ttk.Scrollbar(table,orient='horizontal',command=self.tree.xview); xbar.grid(row=1,column=0,sticky='ew')
        self.tree.configure(yscrollcommand=scrollbar.set,xscrollcommand=xbar.set)
        table.rowconfigure(0,weight=1); table.columnconfigure(0,weight=1)
        for tag,color in [('complete','#16794C'),('warning','#A56808'),('failed','#B42332'),('cancelled','#697386'),('interrupted','#A56808'),('active','#1D4ED8')]:
            self.tree.tag_configure(tag,foreground=color)
        self.tree.bind('<<TreeviewSelect>>',lambda e:self.details())
        self.tree.bind('<ButtonRelease-1>',self.cell_action)
        rowtools=ttk.Frame(left); rowtools.pack(fill='x',pady=(10,0))
        for label,command in [('移除记录',self.remove),('重新排队',self.retry),('取消当前',self.cancel_current)]:
            ttk.Button(rowtools,text=label,command=command).pack(side='left',padx=(0,6))
        ttk.Label(right,text='结果与警告',font=('Microsoft YaHei UI',12,'bold')).pack(anchor='w',pady=(3,10))
        self.preview_label=tk.Label(right,text='选择任务查看详情\n转换后显示预览',bg='#E7EBF1',fg='#748197',height=13,width=33)
        self.preview_label.pack(fill='x')
        self.detail_text=tk.Text(right,height=12,width=36,wrap='word',bg='white',fg='#334155',font=('Microsoft YaHei UI',10),relief='flat',padx=12,pady=12)
        self.detail_text.pack(fill='both',expand=True,pady=10)
        self.detail_text.configure(state='disabled')
        actions=ttk.Frame(right); actions.pack(fill='x')
        ttk.Button(actions,text='打开 Blender',command=self.open_selected).pack(side='left',padx=(0,5))
        ttk.Button(actions,text='📁 所在目录',command=self.folder_selected).pack(side='left')
        ttk.Button(right,text='查看运行日志',command=self.logs_selected).pack(fill='x',pady=(8,0))
        footer=ttk.Frame(page); footer.pack(fill='x',pady=(14,0))
        self.stats=tk.StringVar()
        ttk.Label(footer,textvariable=self.stats,style='Muted.TLabel').pack(side='left')
        self.progress=ttk.Progressbar(footer,mode='indeterminate',length=160)
        self.progress.pack(side='right')
        self.notice=tk.StringVar(value='就绪。添加任务后点击“开始队列”。')
        ttk.Label(page,textvariable=self.notice,style='Muted.TLabel',wraplength=1150).pack(anchor='w',pady=(8,0))

    def save_recursive(self):
        self.settings['recursive']=self.recursive.get(); write_json(self.storage/'settings.json',self.settings)

    def add_files(self):
        paths=filedialog.askopenfilenames(parent=self.root,title='添加 Max 文件',filetypes=[('3ds Max','*.max')])
        if paths:self.add_paths(paths)

    def add_folder(self):
        path=filedialog.askdirectory(parent=self.root,title='添加资产文件夹（也可直接拖入多个文件夹）')
        if path:self.add_paths([path])

    def paste_paths(self):
        dialog=tk.Toplevel(self.root); dialog.title('批量添加路径'); dialog.geometry('640x370'); dialog.transient(self.root)
        ttk.Label(dialog,text='每行一个文件或文件夹路径，支持中文和带空格的路径。').pack(anchor='w',padx=15,pady=12)
        text=tk.Text(dialog,wrap='none',font=('Microsoft YaHei UI',10)); text.pack(fill='both',expand=True,padx=15)
        try:text.insert('1.0',self.root.clipboard_get())
        except tk.TclError:pass
        def submit():
            paths=[s.strip().strip('"') for s in text.get('1.0','end').splitlines() if s.strip()]
            dialog.destroy(); self.add_paths(paths)
        ttk.Button(dialog,text='添加到队列',style='Accent.TButton',command=submit).pack(anchor='e',padx=15,pady=12)

    def add_paths(self,paths):
        found=[]; errors=[]
        for path in paths:
            try:found.extend(runner.discover([path],self.recursive.get()))
            except Exception as error:errors.append(str(error))
        added=self.store.add(found)
        self.notice.set(f'已添加 {len(added)} 个任务；重复文件已跳过。'+(' '+errors[0] if errors else ''))
        self.refresh()

    def start(self):
        if self.closing:return
        if self.scanning:
            self.notice.set('正在检测软件，请稍候。'); return
        self.running=True
        self.notice.set('队列运行中。完成后不会自动打开 Blender。')
        self.schedule()

    def pause(self):
        self.running=False
        self.notice.set('已暂停后续任务；当前任务继续完成。' if self.active else '队列已暂停。')
        self.refresh()

    def schedule(self):
        if self.active or not self.running or self.closing:return
        job=self.store.pending()
        if not job:
            self.running=False; self.notice.set('队列已处理完毕。点击结果按钮查看工程。'); self.refresh(); return
        self.active=job.id; self.cancel_event=threading.Event()
        job.started=time.time(); job.status='starting'; job.message='启动转换进程。'
        self.store.save(); self.refresh(); self.progress.start(12)
        config=dict(self.settings)
        config['_state_dir']=str(self.storage)
        def worker():
            try:
                runner.convert_one(job.source,config,event=lambda **data:self.events.put(('update',job.id,data)),cancel=self.cancel_event)
            except runner.Cancelled as error:
                self.events.put(('update',job.id,{'status':'cancelled','message':str(error),'seconds':time.time()-job.started}))
            except Exception as error:
                self.logger.exception('CONVERSION_FAILED source=%s',job.source)
                stage=getattr(error,'failed_stage','启动')
                self.events.put(('update',job.id,{'status':'failed','message':f'失败阶段：{stage}\n{error}','seconds':time.time()-job.started}))
            finally:self.events.put(('finished',job.id,{}))
        threading.Thread(target=worker,name='conversion-worker',daemon=False).start()

    def poll(self):
        try:
            while True:
                kind,job_id,data=self.events.get_nowait()
                if kind=='scan':
                    self.scanning=False
                    self.scan_result=data
                    write_json(self.storage/'discovery.json',data)
                    self.settings=installation.apply_recommendations(self.settings,data)
                    write_json(self.storage/'settings.json',self.settings)
                    self.logger.info('DISCOVERY_COMPLETE %s',json.dumps(data,ensure_ascii=False))
                    ready=all(self.settings.get(k) for k in ('max_batch','max_plugin','blender','blender_plugin'))
                    self.notice.set('检测完成。可在“测试 / 日志”查看版本和插件。' if ready else '部分软件或插件未找到，请查看“测试 / 日志”或手动设置。')
                    self.refresh_diagnostics()
                    continue
                if kind=='scan_error':
                    self.scanning=False; self.notice.set('检测失败：'+data['error'])
                    self.refresh_diagnostics(); continue
                if kind=='bundle':
                    if data.get('error'):
                        messagebox.showerror('导出失败',data['error'],parent=self.root)
                    else:
                        self.notice.set('诊断包已保存：'+data['path'])
                        messagebox.showinfo('诊断包已导出','将此 ZIP 发回即可：\n'+data['path'],parent=self.root)
                    continue
                job=next((j for j in self.store.jobs if j.id==job_id),None)
                if kind=='update' and job:
                    for key,value in data.items():setattr(job,key,value)
                    self.store.save(); self.refresh()
                elif kind=='finished':
                    self.active=None; self.cancel_event=None; self.progress.stop()
                    self.store.save(); self.refresh()
                    if self.closing:self.root.destroy(); return
                    self.schedule()
        except queue.Empty:pass
        self.root.after(120,self.poll)

    def tick(self):
        if self.active:self.refresh(details=False)
        self.root.after(1000,self.tick)

    def selected(self):
        ids=self.tree.selection()
        return next((j for j in self.store.jobs if j.id in ids),None)

    def refresh(self,details=True):
        selected=set(self.tree.selection())
        existing=set(self.tree.get_children())
        for index,job in enumerate(self.store.jobs):
            elapsed=time.time()-job.started if job.id==self.active and job.status in ACTIVE else job.seconds
            name=f'{Path(job.source).name}  ·  {Path(job.source).parent.name}'
            values=(name,LABELS.get(job.status,job.status),f'{elapsed:.0f}s' if elapsed else '—',len(job.warnings) or '—','打开工程' if job.output else '—','📁')
            tag='active' if job.status in ACTIVE else job.status
            if job.id in existing:self.tree.item(job.id,values=values,tags=(tag,)); existing.remove(job.id)
            else:self.tree.insert('',index,iid=job.id,values=values,tags=(tag,))
            self.tree.move(job.id,'',index)
        for item in existing:self.tree.delete(item)
        kept=[j.id for j in self.store.jobs if j.id in selected]
        if kept:self.tree.selection_set(kept)
        total=len(self.store.jobs)
        complete=sum(j.status in ('complete','warning') for j in self.store.jobs)
        failed=sum(j.status=='failed' for j in self.store.jobs)
        pending=sum(j.status=='pending' for j in self.store.jobs)
        self.stats.set(f'共 {total} 项   ·   等待 {pending}   ·   完成 {complete}   ·   失败 {failed}')
        self.start_button.configure(text='继续队列' if self.active and not self.running else '▶ 开始队列',state='disabled' if self.running or self.closing else 'normal')
        self.pause_button.configure(state='normal' if self.running else 'disabled')
        if details:self.details()
        self.refresh_diagnostics()

    def details(self):
        job=self.selected()
        if not job:return
        text=f'{LABELS.get(job.status,job.status)}\n{job.message}\n\n源文件\n{job.source}\n\n结果\n{job.output or "尚未生成"}\n\n警告\n'
        text+='\n'.join(job.warnings) if job.warnings else '暂无警告。'
        if job.job_dir:text+='\n\n运行记录\n'+job.job_dir
        self.detail_text.configure(state='normal'); self.detail_text.delete('1.0','end'); self.detail_text.insert('1.0',text); self.detail_text.configure(state='disabled')
        preview=Path(job.job_dir)/'preview.png' if job.job_dir else None
        marker=str(preview) if preview and preview.is_file() else ''
        if marker!=self.last_preview:
            self.last_preview=marker; self.photo=None
            if marker:
                try:
                    from PIL import Image,ImageTk
                    im=Image.open(marker); im.thumbnail((370,275)); self.photo=ImageTk.PhotoImage(im)
                    self.preview_label.configure(image=self.photo,text='',height=0,width=0)
                except Exception:self.preview_label.configure(image='',text='预览暂时无法显示',height=13)
            else:self.preview_label.configure(image='',text='转换后显示预览',height=13,width=33)

    def cell_action(self,event):
        row=self.tree.identify_row(event.y); col=self.tree.identify_column(event.x)
        if row and col in ('#5','#6'):
            self.tree.selection_set(row)
            if col=='#5':self.open_selected()
            else:self.folder_selected()

    def open_selected(self):
        job=self.selected()
        if not job or not job.output:return
        if not Path(job.output).is_file():
            messagebox.showwarning('结果不存在','文件可能已被移动。',parent=self.root); return
        try:runner.open_blender(self.settings,job.output,job.job_dir)
        except Exception as error:messagebox.showerror('打开失败',str(error),parent=self.root)

    def folder_selected(self):
        job=self.selected()
        if job:
            try:os.startfile(str(Path(job.output or job.source).parent))
            except OSError as error:messagebox.showerror('打开目录失败',str(error),parent=self.root)

    def logs_selected(self):
        job=self.selected()
        if job and job.job_dir and Path(job.job_dir).is_dir():os.startfile(job.job_dir)

    def cancel_current(self):
        if self.active and self.cancel_event:
            job=next(j for j in self.store.jobs if j.id==self.active)
            if job.status in ACTIVE:
                self.cancel_event.set(); job.status='cancelling'; job.message='正在结束本次转换进程。'; self.refresh()

    def retry(self):
        ids=set(self.tree.selection())
        self.store.add([j.source for j in self.store.jobs if j.id in ids and j.status in TERMINAL],allow_duplicate=True)
        self.refresh()

    def remove(self):
        self.store.remove(set(self.tree.selection())); self.refresh()

    def preferences(self):
        if self.scanning:
            self.notice.set('请等自动检测完成后再修改设置。'); return
        dialog=tk.Toplevel(self.root); dialog.title('转换设置'); dialog.geometry('780x430'); dialog.transient(self.root)
        frame=ttk.Frame(dialog,padding=18); frame.pack(fill='both',expand=True); frame.columnconfigure(1,weight=1)
        fields={}
        labels=[('max_batch','Max 批处理程序（选普通 Max 会自动匹配）'),('max_plugin','Max 导出插件（MaxToBlender.mse / export.mse）'),('blender','Blender.exe'),('blender_plugin','Blender 插件 __init__.py（留空自动找）')]
        for row,(key,label) in enumerate(labels):
            ttk.Label(frame,text=label).grid(row=row*2,column=0,columnspan=3,sticky='w',pady=(7,3))
            var=tk.StringVar(value=self.settings.get(key,'')); fields[key]=var
            ttk.Entry(frame,textvariable=var).grid(row=row*2+1,column=0,columnspan=2,sticky='ew')
            def browse(k=key,v=var):
                value=filedialog.askdirectory(parent=dialog) if k=='output' else filedialog.askopenfilename(parent=dialog)
                if value:v.set(value)
            ttk.Button(frame,text='浏览',command=browse).grid(row=row*2+1,column=2,padx=(8,0))
        timeout=tk.StringVar(value=str(self.settings['timeout_seconds']))
        ttk.Label(frame,text='单个任务超时（秒）').grid(row=11,column=0,sticky='w')
        ttk.Entry(frame,textvariable=timeout,width=12).grid(row=11,column=1,sticky='w')
        def save():
            try:
                seconds=int(timeout.get())
                if seconds<10:raise ValueError('超时至少 10 秒。')
                proposed=dict(self.settings)
                for key,var in fields.items():proposed[key]=var.get().strip().strip('"')
                corrected=installation.normalize_config(proposed,strict=True)
                adjusted=not installation.same_path(proposed.get('max_batch'),corrected.get('max_batch')) if proposed.get('max_batch') else False
                self.settings=corrected
                self.settings.update(timeout_seconds=seconds,output='')
                write_json(self.storage/'settings.json',self.settings); dialog.destroy()
                self.logger.info('SETTINGS_SAVED %s',json.dumps(self.settings,ensure_ascii=False))
                self.refresh_diagnostics()
                self.notice.set(('已自动改用同目录的 3dsmaxbatch.exe。' if adjusted else '')+'设置已保存，后续任务使用新设置。')
            except ValueError as error:messagebox.showerror('设置无效',str(error),parent=dialog)
        ttk.Button(frame,text='保存设置',style='Accent.TButton',command=save).grid(row=12,column=2,sticky='e',pady=15)

    def scan_programs(self):
        if self.scanning or self.active or self.running:
            self.notice.set('检测需等待当前转换完成。'); return
        self.scanning=True
        self.notice.set('正在查找 Max、Blender 及其插件……')
        self.refresh_diagnostics()
        config=dict(self.settings)
        def worker():
            try:self.events.put(('scan',None,installation.scan_installations(config)))
            except Exception as error:
                self.logger.exception('DISCOVERY_FAILED')
                self.events.put(('scan_error',None,{'error':str(error)}))
        threading.Thread(target=worker,name='installation-scan',daemon=True).start()

    def diagnostics_panel(self):
        if self.diagnostic_window and self.diagnostic_window.winfo_exists():
            self.diagnostic_window.lift(); return self.diagnostic_window
        dialog=tk.Toplevel(self.root); dialog.title('测试 / 日志'); dialog.geometry('920x620'); dialog.transient(self.root)
        self.diagnostic_window=dialog
        frame=ttk.Frame(dialog,padding=16); frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='软件检测与诊断日志',font=('Microsoft YaHei UI',15,'bold')).pack(anchor='w')
        ttk.Label(frame,text='日志包包含本机路径、版本、队列、警告和错误；不包含模型、贴图或插件。',wraplength=860).pack(anchor='w',pady=8)
        controls=ttk.Frame(frame); controls.pack(fill='x',pady=(0,10))
        self.scan_button=ttk.Button(controls,text='重新检测',command=self.scan_programs); self.scan_button.pack(side='left')
        self.apply_button=ttk.Button(controls,text='使用推荐版本',command=self.use_recommendation); self.apply_button.pack(side='left',padx=8)
        ttk.Button(controls,text='导出诊断包 ZIP',style='Accent.TButton',command=self.export_diagnostics).pack(side='right')
        body=ttk.Frame(frame); body.pack(fill='both',expand=True)
        self.diagnostic_text=tk.Text(body,wrap='word',font=('Microsoft YaHei UI',10),padx=10,pady=10)
        scrollbar=ttk.Scrollbar(body,command=self.diagnostic_text.yview)
        scrollbar.pack(side='right',fill='y'); self.diagnostic_text.pack(fill='both',expand=True)
        self.diagnostic_text.configure(yscrollcommand=scrollbar.set)
        self.refresh_diagnostics()
        return dialog

    def refresh_diagnostics(self):
        if not self.diagnostic_window or not self.diagnostic_window.winfo_exists():return
        lines=[f'工具版本：{__version__}', '检测中……' if self.scanning else '当前使用']
        for key,label in [('max_batch','Max'),('max_plugin','Max 插件'),('blender','Blender'),('blender_plugin','Blender 插件')]:
            lines.append(f'{label}：{self.settings.get(key) or "尚未找到"}')
        lines+=['','检测结果（按版本从高到低；推荐已找到插件的最高版本）']
        for kind in ('max','blender'):
            rows=self.scan_result.get(kind,[])
            eligible=[r for r in rows if r['plugin'] and not r['error']]
            best=max(eligible,key=lambda r:installation.version_key(r['version'])) if eligible else None
            if not rows:lines.append(kind+'：未发现安装，或尚未检测。')
            for row in rows:
                lines.append(f'\n{"★ 推荐 " if row is best else ""}{kind} {row["version"] or "版本未知"} · {row["error"] or "已找到插件"}\n{row["executable"]}\n{row["plugin"]}\n{row.get("note", "")}')
        lines+=['',self.scan_result.get('scope','')]+self.scan_result.get('notes',[])+['', '最近运行']
        for path in sorted((self.storage/'diagnostics/attempts').glob('*.json'),reverse=True)[:8]:
            try:
                row=json.loads(path.read_text(encoding='utf-8'))
                lines.append(f'{row["started_at"]} · {row["status"]} · {row.get("failed_stage") or row.get("stage", "")}\n{row["source"]["path"]}\n{row.get("error", "")}')
            except (OSError,ValueError,KeyError):pass
        lines+=['', '诊断记录目录：'+str(self.storage/'diagnostics')]
        self.diagnostic_text.configure(state='normal'); self.diagnostic_text.delete('1.0','end')
        self.diagnostic_text.insert('1.0','\n'.join(lines)); self.diagnostic_text.configure(state='disabled')
        disabled=self.scanning or self.active or self.running
        self.scan_button.configure(state='disabled' if disabled else 'normal')
        available=any(r.get('plugin') and not r.get('error') for k in ('max','blender') for r in self.scan_result.get(k,[]))
        self.apply_button.configure(state='disabled' if disabled or not available else 'normal')

    def use_recommendation(self):
        if self.active or self.running or self.scanning:return
        self.settings=installation.apply_recommendations(self.settings,self.scan_result,force=True)
        write_json(self.storage/'settings.json',self.settings)
        self.logger.info('RECOMMENDATIONS_APPLIED %s',json.dumps(self.settings,ensure_ascii=False))
        self.refresh_diagnostics()
        self.notice.set('已使用找到插件的最高版本。')

    def export_diagnostics(self):
        path=filedialog.asksaveasfilename(parent=self.diagnostic_window,title='保存诊断包',defaultextension='.zip',
            initialfile='MaxToBlender-diagnostics-'+time.strftime('%Y%m%d-%H%M%S')+'.zip',filetypes=[('ZIP','*.zip')])
        if not path:return
        settings=dict(self.settings); jobs=[asdict(j) for j in self.store.jobs]
        def worker():
            try:
                result=diagnostics.export_bundle(path,self.storage,settings,jobs)
                self.events.put(('bundle',None,{'path':result}))
            except Exception as error:
                self.logger.exception('DIAGNOSTICS_EXPORT_FAILED')
                self.events.put(('bundle',None,{'error':str(error)}))
        threading.Thread(target=worker,name='diagnostics-export',daemon=False).start()

    def close(self):
        if self.active:
            if not messagebox.askyesno('退出转换队列','退出会取消当前转换，保留所有源文件与已有结果。确定退出？',parent=self.root):return
            self.running=False; self.closing=True; self.cancel_current()
            self.notice.set('正在停止本次转换进程，请稍候……')
        else:
            self.store.save(); self.root.destroy()

def main(storage=None):
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError,OSError):pass
    location=Path(storage) if storage else state_root()
    logger=logging.getLogger('max_to_blender')
    root=Root()
    def callback_error(kind,value,tb):
        logger.error('GUI_CALLBACK_FAILED',exc_info=(kind,value,tb))
        messagebox.showerror('操作失败',f'{value}\n可在“测试 / 日志”导出诊断包。',parent=root)
    root.report_callback_exception=callback_error
    try:
        with runner.file_lock(location/'app.lock'):
            App(root,location); root.mainloop()
    except Exception as error:
        logger.exception('GUI_START_FAILED')
        messagebox.showerror('Max → Blender',str(error),parent=root)
        root.destroy()

def smoke_test(report_path):
    """Exercise the real frozen GUI without Max, Blender, or persistent user state."""
    report_path=Path(report_path).resolve()
    location=report_path.parent/'gui-smoke-state'
    root=Root(); app=App(root,location,smoke=True)
    app.store.jobs=[]
    source=location/'example.max'; source.write_bytes(b'test')
    app.add_paths([str(source)])
    job=app.store.jobs[0]
    job.status='warning'; job.warnings=['测试警告：未找到贴图']; job.output=str(location/'example.blend'); job.seconds=36
    app.refresh(); app.tree.selection_set(job.id); app.details(); root.update()
    assert app.tree.item(job.id,'values')[1]=='完成 · 有警告'
    assert not app.running and app.active is None
    assert '测试警告' in app.detail_text.get('1.0','end')
    assert root.winfo_width()>=980
    diagnostic=app.diagnostics_panel(); root.update()
    assert '工具版本：'+__version__ in app.diagnostic_text.get('1.0','end')
    diagnostic.destroy()
    from unittest.mock import patch
    app.store.add([source],allow_duplicate=True)
    def fake_convert(source,config,event,cancel):
        event(status='complete',message='test completed',output=str(location/'test.blend'),seconds=0.1)
        return {}
    with patch.object(runner,'validate_config'),patch.object(runner,'convert_one',side_effect=fake_convert),patch.object(runner,'open_blender') as opened:
        app.start()
        deadline=time.time()+5
        while (app.active or app.running) and time.time()<deadline:
            root.update(); time.sleep(0.01)
        assert app.active is None and not app.running
        opened.assert_not_called()
    bundle=report_path.with_name(report_path.stem+'-'+str(time.time_ns())+'.zip')
    app.diagnostics_panel()
    with patch.object(filedialog,'asksaveasfilename',return_value=str(bundle)),patch.object(messagebox,'showinfo') as info:
        app.export_diagnostics()
        deadline=time.time()+5
        while not info.called and time.time()<deadline:
            root.update(); time.sleep(0.01)
        assert bundle.is_file() and info.called
    write_json(report_path,{'ok':True,'rows':len(app.tree.get_children()),'drag_drop':bool(DND_FILES),'no_auto_start':True,'completion_did_not_open_blender':True,'warning_visible':True,'diagnostics_panel':True,'diagnostics_export_button':True,'diagnostics_zip':str(bundle),'window':[root.winfo_width(),root.winfo_height()]})
    app.store.save(); root.destroy()
