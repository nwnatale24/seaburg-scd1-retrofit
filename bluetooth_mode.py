"""Async fixed service operations; only tick mutates controller state."""
import json, queue, subprocess, threading, time
from pathlib import Path

class BluetoothMode:
    helper='/usr/local/sbin/seeburg-bluetooth'
    def __init__(self,c):
        self.c=c;self.mode=False;self.busy=False;self.operation=None;self.pending_stop=False
        self.saved=None;self.resume=None;self.error='';self.connected=[];self.pairing=False
        self.audio_active=False;self.results=queue.SimpleQueue();self.next_poll=time.monotonic()+3
        self.installed=Path(self.helper).is_file()
        self.initializing=self.installed
        # Always begin in jukebox mode, even after an interrupted previous run.
        if self.installed:self.launch('off')
    def launch(self,operation):
        if self.busy:raise ValueError('Bluetooth operation in progress; try again shortly')
        self.busy=True;self.operation=operation
        def job():
            try:
                result=subprocess.run(['sudo','-n',self.helper,operation],capture_output=True,text=True,timeout=45)
                if result.returncode:raise RuntimeError(result.stderr.strip() or 'Bluetooth service operation failed')
                self.results.put((operation,result.stdout,None))
            except Exception as exc:self.results.put((operation,'',str(exc)))
        self.worker=threading.Thread(target=job,daemon=True)
        self.worker.start()

    def close(self):
        worker=getattr(self,'worker',None)
        if worker:
            worker.join(timeout=46)
        if self.installed:
            subprocess.run(['sudo','-n',self.helper,'off'],capture_output=True,timeout=45)
    def request(self,operation):
        if not self.installed:raise ValueError('Run sudo bash setup_bluetooth.sh admin first')
        if self.busy:raise ValueError('Bluetooth operation in progress; try again shortly')
        if operation=='on':
            if self.mode:return dict(message='Already in Bluetooth mode')
            self.mode=True;self.c.reset()
            if self.c.current:
                self.saved=(self.c.current,self.c.position,self.c.paused)
                self.pending_stop=True;self.c.player.send(['stop']);self.c.finish()
        elif operation=='off':pass
        elif operation=='pair':
            if not self.mode:raise ValueError('Switch to Bluetooth mode before pairing')
        elif operation!='cancel':raise ValueError('Unknown Bluetooth operation')
        self.launch(operation)
        return dict(message='Bluetooth operation started')
    def restore(self):
        self.mode=False
        if self.saved:
            row,pos,paused=self.saved
            self.c.queue.appendleft(row);self.resume=(pos,paused);self.saved=None
    def tick(self):
        while not self.results.empty():
            op,output,error=self.results.get();self.busy=False;self.operation=None;self.error=error or ''
            if error:
                if op=='on':
                    # Ensure any partially started audio service is stopped before resuming.
                    self.launch('off')
                self.c.status='Bluetooth: '+error
                features=self.c.features
                if features.mode and features.selected in ('4','5'):
                    features.phase='RESULT';features.menu_text='FAIL';features.menu_start=time.monotonic()
            elif op=='off':
                self.restore();self.pairing=False;self.audio_active=False
                self.connected=[];self.initializing=False
            elif op=='on':self.audio_active=True;self.c.status='Bluetooth mode: connect your phone'
            elif op=='pair':self.pairing=True;self.c.status='Bluetooth pairing open for 120 seconds'
            elif op=='cancel':self.pairing=False
            elif op=='status':
                state=json.loads(output);self.connected=state['connected'];self.pairing=state['pairing'];self.audio_active=state['audio_active']
            self.next_poll=time.monotonic()+3
        if self.installed and not self.busy and time.monotonic()>=self.next_poll:self.launch('status')
    def state(self):
        return dict(audio_mode='bluetooth' if self.mode else 'jukebox',bluetooth_busy=self.busy and self.operation != 'status',
          bluetooth_installed=self.installed,bluetooth_connected=self.connected,bluetooth_pairing=self.pairing,
          bluetooth_error=self.error,bluetooth_audio_active=self.audio_active,
          suspended_track=self.saved[0][2] if self.saved else None)
