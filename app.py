"""Standalone desktop app. The Practice Client and osu! APIs are not required."""
import argparse
import json
import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
import repair

VERSION='0.1.1'

class App:
    def __init__(self,root,auto_prompt=True,closed_guard=repair.assert_osu_closed):
        self.root=root;self.closed_guard=closed_guard;self.events=queue.Queue();self.cancel=threading.Event()
        self.worker=None;self.plan=None;self.saved=None;self.issues=[];self.groups={};self.closing=False;self.committing=False;self.progress_latest=None
        root.title(f'osu! Replay Repair {VERSION}');root.geometry('1080x680');root.minsize(900,560)
        style=ttk.Style(root)
        if 'vista' in style.theme_names():style.theme_use('vista')
        style.configure('.',font=('Segoe UI',10));style.configure('Treeview',rowheight=26)
        style.configure('Treeview.Heading',font=('Segoe UI',10,'bold'));style.configure('Title.TLabel',font=('Segoe UI',21,'bold'))
        body=ttk.Frame(root,padding=22);body.pack(fill='both',expand=True);body.columnconfigure(1,weight=1);body.rowconfigure(7,weight=1)
        ttk.Label(body,text='Recover your local replays',style='Title.TLabel').grid(row=0,column=0,columnspan=3,sticky='w')
        ttk.Label(body,text='Back up first. Review missing entries. Update scores.db when you are ready.').grid(row=1,column=0,columnspan=3,sticky='w',pady=(4,18))
        self.backup_path=tk.StringVar();self.osu_path=tk.StringVar();self.status=tk.StringVar(value='Choose a backup location to begin.')
        self.path_buttons=[]
        for row,label,var,command in [(2,'1  Backup location',self.backup_path,self.choose_backup),(3,'2  osu! folder',self.osu_path,self.choose_osu)]:
            ttk.Label(body,text=label).grid(row=row,column=0,sticky='w',padx=(0,16),pady=5)
            ttk.Entry(body,textvariable=var,state='readonly').grid(row=row,column=1,sticky='ew',pady=5)
            button=ttk.Button(body,text='Browse…',command=command);button.grid(row=row,column=2,padx=(10,0));self.path_buttons.append(button)
        self.path_buttons[1].configure(state='disabled')
        actions=ttk.Frame(body);actions.grid(row=4,column=0,columnspan=3,sticky='ew',pady=(14,12))
        self.scan_button=ttk.Button(actions,text='Back up & scan',command=self.start_scan,state='disabled');self.scan_button.pack(side='left')
        self.update_button=ttk.Button(actions,text='Update scores.db',command=self.start_update,state='disabled');self.update_button.pack(side='left',padx=8)
        self.cancel_button=ttk.Button(actions,text='Cancel',command=self.cancel.set,state='disabled');self.cancel_button.pack(side='left')
        self.backup_button=ttk.Button(actions,text='Open backup',command=self.open_backup,state='disabled');self.backup_button.pack(side='right')
        self.issue_button=ttk.Button(actions,text='Issues (0)',command=self.show_issues);self.issue_button.pack(side='right',padx=8)
        self.summary=tk.StringVar(value='No scan yet. Your replay files will not be changed.')
        ttk.Label(body,textvariable=self.summary).grid(row=5,column=0,columnspan=3,sticky='w',pady=(0,8))
        ttk.Label(body,text='Missing replay entries',font=('Segoe UI',11,'bold')).grid(row=6,column=0,columnspan=3,sticky='w',pady=(0,5))
        table=ttk.Frame(body);table.grid(row=7,column=0,columnspan=3,sticky='nsew');table.columnconfigure(0,weight=1);table.rowconfigure(0,weight=1)
        self.tree=ttk.Treeview(table,columns=('mode','missing','player','score','date'),show='tree headings')
        self.tree.heading('#0',text='Map / difficulty → replay file');self.tree.column('#0',width=420,minwidth=200)
        for col,label,width in [('mode','Mode',65),('missing','Missing',60),('player','Player',105),('score','Score',85),('date','Replay date',145)]:
            self.tree.heading(col,text=label);self.tree.column(col,width=width,minwidth=50,stretch=False)
        self.tree.grid(row=0,column=0,sticky='nsew');scroll=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview);scroll.grid(row=0,column=1,sticky='ns');self.tree.configure(yscrollcommand=scroll.set)
        horizontal=ttk.Scrollbar(table,orient='horizontal',command=self.tree.xview);horizontal.grid(row=1,column=0,sticky='ew');self.tree.configure(xscrollcommand=horizontal.set)
        self.work_label=tk.StringVar(value='Backup / scan');ttk.Label(body,textvariable=self.work_label).grid(row=8,column=0,columnspan=3,sticky='w',pady=(12,3))
        self.work_bar=ttk.Progressbar(body);self.work_bar.grid(row=9,column=0,columnspan=3,sticky='ew')
        self.repair_label=tk.StringVar(value='Repair: waiting for scan');ttk.Label(body,textvariable=self.repair_label).grid(row=10,column=0,columnspan=3,sticky='w',pady=(8,3))
        self.repair_bar=ttk.Progressbar(body);self.repair_bar.grid(row=11,column=0,columnspan=3,sticky='ew')
        ttk.Label(body,textvariable=self.status,wraplength=990).grid(row=12,column=0,columnspan=3,sticky='w',pady=(10,0))
        root.protocol('WM_DELETE_WINDOW',self.close);root.after(40,self.poll)
        if auto_prompt:root.after(150,self.choose_backup)

    def choose_backup(self):
        path=filedialog.askdirectory(parent=self.root,title='1. Choose where to save the complete backup',mustexist=True)
        if path:
            self.backup_path.set(path);self.path_buttons[1].configure(state='normal');self.invalidate()
            if not self.osu_path.get():self.root.after(50,self.choose_osu)

    def choose_osu(self):
        if not self.backup_path.get():return
        path=filedialog.askdirectory(parent=self.root,title='2. Select the osu!stable folder containing scores.db and Data',mustexist=True)
        if path:self.osu_path.set(path);self.invalidate()

    def invalidate(self):
        self.plan=None;self.saved=None;self.update_button.configure(state='disabled');self.backup_button.configure(state='disabled')
        self.scan_button.configure(state='normal' if self.backup_path.get() and self.osu_path.get() else 'disabled')
        self.status.set('Close osu!, then choose Back up & scan.')

    def post(self,event):
        if event['kind']=='progress':self.progress_latest=event
        else:self.events.put(event)

    def run(self,fn):
        if self.worker and self.worker.is_alive():return
        self.cancel.clear();self.committing=False
        for button in [*self.path_buttons,self.scan_button,self.update_button]:button.configure(state='disabled')
        self.cancel_button.configure(state='normal')
        def work():
            try:fn()
            except repair.Cancelled as error:self.post(dict(kind='cancelled',message=str(error)))
            except Exception as error:self.post(dict(kind='error',message=f'{type(error).__name__}: {error}'))
            finally:self.post(dict(kind='idle'))
        self.worker=threading.Thread(target=work,name='replay-repair',daemon=True);self.worker.start()

    def start_scan(self):
        root=Path(self.osu_path.get());destination=Path(self.backup_path.get())
        self.plan=None;self.saved=None;self.issues=[];self.groups={};self.tree.delete(*self.tree.get_children());self.issue_button.configure(text='Issues (0)')
        self.summary.set('Creating and verifying a full backup…');self.repair_label.set('Repair: waiting for scan');self.repair_bar['value']=0
        def work():
            saved=repair.backup(root,destination,self.post,self.cancel,self.closed_guard)
            plan=repair.scan(root,self.post,self.cancel)
            (saved.folder/'scan-report.json').write_text(json.dumps(dict(maps=len(plan.additions),missing_replays=plan.count,issues=plan.issues,replays=plan.rows),indent=2),encoding='utf-8')
            self.post(dict(kind='plan',plan=plan,saved=saved))
        self.run(work)

    def start_update(self):
        if not self.plan or not self.saved or not self.plan.count:return
        plan=self.plan;saved=self.saved
        self.run(lambda:repair.apply(plan,saved,self.post,self.cancel,self.closed_guard))

    def poll(self):
        progress=self.progress_latest;self.progress_latest=None
        if progress:self.handle(progress)
        for _ in range(200):
            try:event=self.events.get_nowait()
            except queue.Empty:break
            self.handle(event)
        if self.closing and not (self.worker and self.worker.is_alive()):self.root.destroy();return
        self.root.after(40,self.poll)

    def handle(self,e):
        kind=e['kind']
        if kind=='phase':self.status.set(e['text'])
        elif kind=='progress':
            phase=e['phase'];done=e['done'];total=e['total'];percent=100*done/total if total else 0
            if phase=='Repair':self.repair_bar['value']=percent;self.repair_label.set(f'Repair: {done:,} / {total:,} affected maps prepared')
            else:
                self.work_bar['value']=percent
                units='bytes' if phase=='Backup' else 'files'
                self.work_label.set(f'{phase}: {done:,} / {total:,} {units} ({percent:.0f}%)')
            self.status.set(f'{phase}: {e.get("text","")}')
        elif kind=='backup':self.status.set(f'Backup verified: {e["path"]}')
        elif kind=='missing':
            key=e['checksum']
            if key not in self.groups:self.groups[key]=self.tree.insert('','end',text=e['map'],values=(e['mode'],0,'','',''))
            node=self.groups[key];self.tree.set(node,'missing',e['map_count'])
            if self.tree.set(node,'mode')!=e['mode']:self.tree.set(node,'mode','Mixed')
            self.tree.insert(node,'end',text=e['file'],values=(e['mode'],'',e['player'],f'{e["score"]:,}',e['date']))
            self.summary.set(f'{e["missing_replays"]:,} missing replay entries across {e["affected_maps"]:,} maps')
        elif kind=='issue':self.issues.append(e);self.issue_button.configure(text=f'Issues ({len(self.issues)})')
        elif kind=='plan':
            self.progress_latest=None
            self.plan=e['plan'];self.saved=e['saved'];self.issues=self.plan.issues
            self.issue_button.configure(text=f'Issues ({len(self.issues)})');self.backup_button.configure(state='normal')
            self.repair_label.set(f'Repair: 0 / {len(self.plan.additions):,} affected maps')
            self.summary.set(f'{self.plan.count:,} missing replay entries across {len(self.plan.additions):,} maps · {len(self.issues):,} issues')
            self.status.set('Review the list, then click Update scores.db.' if self.plan.count else 'No recoverable missing entries found. Nothing will be changed.')
        elif kind=='committing':self.committing=True;self.cancel_button.configure(state='disabled');self.status.set('Replacing and verifying scores.db…')
        elif kind=='complete':
            self.progress_latest=None
            self.plan=None;self.repair_bar['value']=100;self.repair_label.set(f'Repair complete: {e["maps"]:,} / {e["maps"]:,} maps')
            self.status.set(f'Added {e["added"]:,} replay entries. Existing entries and replay files preserved. You can start osu! now.')
        elif kind in ('error','cancelled'):
            self.progress_latest=None
            self.plan=None;self.status.set(e['message'])
            self.summary.set('Stopped. Review the message below; backups remain available.')
        elif kind=='idle':
            self.progress_latest=None
            self.cancel_button.configure(state='disabled')
            for button in self.path_buttons:button.configure(state='normal')
            self.scan_button.configure(state='normal' if self.osu_path.get() else 'disabled')
            self.update_button.configure(state='normal' if self.plan and self.plan.count and self.saved else 'disabled')

    def open_backup(self):
        if self.saved and os.name=='nt':os.startfile(self.saved.folder)

    def show_issues(self):
        window=tk.Toplevel(self.root);window.title('Scan issues');window.geometry('850x420')
        text=tk.Text(window,wrap='word',font=('Segoe UI',10));text.pack(fill='both',expand=True)
        text.insert('end','\n\n'.join(f'{e["file"]}\n{e["reason"]}' for e in self.issues) or 'No issues reported.');text.configure(state='disabled')

    def close(self):
        if self.worker and self.worker.is_alive():
            self.closing=True
            if not self.committing:self.cancel.set()
            self.status.set('Finishing safely before closing…')
        else:self.root.destroy()

def main():
    parser=argparse.ArgumentParser(description='osu!stable replay-index repair')
    parser.add_argument('--audit',type=Path,help='Read-only scan of an osu! folder; no backup or database write')
    parser.add_argument('--report',type=Path,help='Save audit JSON')
    parser.add_argument('--self-test',type=Path,help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.self_test:
        from selftest import run
        run(args.self_test);return
    if args.audit:
        plan=repair.scan(args.audit);result=dict(missing_maps=len(plan.additions),missing_replays=plan.count,issues=plan.issues,replays=plan.rows)
        if args.report:args.report.write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(json.dumps(dict(missing_maps=result['missing_maps'],missing_replays=result['missing_replays'],issues=len(result['issues'])),ensure_ascii=True));return
    root=tk.Tk();App(root);root.mainloop()

if __name__=='__main__':main()
