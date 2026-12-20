"""Spot Observer. Packaged local UI in an ephemeral WebKit view. No HTTP server."""
import json
import re
import subprocess
import threading
import gi
gi.require_version('Gtk','3.0')
gi.require_version('WebKit2','4.1')
from gi.repository import GLib, Gtk, WebKit2
import broker
import dashboard
import forward
from team import HOME

UI = HOME/'ui'


def page():
    return ((UI/'index.html').read_text()
            .replace('/*STYLE*/',(UI/'style.css').read_text())
            .replace('/*APP*/',(UI/'app.js').read_text()+'\n'+(UI/'live.js').read_text()))


def telegram_setup():
    # Optional existing channel. Never required during onboarding.
    try:
        fields = []
        for label in ('Your Telegram bot token','Your own numeric private chat ID'):
            answer = subprocess.run(['zenity','--title=Optional daily Telegram summary','--entry',
                                     '--hide-text','--text='+label],capture_output=True,text=True)
            if answer.returncode:
                return 'No Telegram change.'
            fields.append(answer.stdout.rstrip('\n'))
        if not re.fullmatch(r'\d+:[\w-]+',fields[0]) or not re.fullmatch(r'[1-9]\d*',fields[1]):
            return 'Invalid format. Nothing saved.'
        if subprocess.run(['zenity','--question','--text=Enable one daily summary to this private chat and replace any previous destination?']).returncode:
            return 'No Telegram change.'
        broker.store_private('telegram',fields)
        return 'Telegram saved for the next daily summary. Delivery is unverified.'
    except Exception:
        return 'Unable to save Telegram settings.'


class Window:
    def __init__(self):
        self.window = Gtk.Window(title='Spot Observer • Live paper test')
        self.window.set_default_size(1170,770)
        self.window.set_size_request(680,540)
        self.window.connect('destroy',lambda *_: Gtk.main_quit())
        self.view = WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
        settings = self.view.get_settings()
        settings.set_enable_developer_extras(False)
        settings.set_enable_html5_local_storage(False)
        settings.set_enable_page_cache(False)
        settings.set_enable_write_console_messages_to_stdout(False)
        self.view.connect('decide-policy',self.policy)
        self.view.connect('permission-request',self.deny)
        manager = self.view.get_user_content_manager()
        manager.connect('script-message-received::observer',self.receive)
        manager.register_script_message_handler('observer')
        self.window.add(self.view)
        self.busy = set()
        self.view.load_html(page(),None)

    def policy(self,view,decision,kind):
        if kind == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore()
            return True
        if kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            if decision.get_navigation_action().get_request().get_uri() != 'about:blank':
                decision.ignore()
                return True
        return False

    def deny(self,view,request):
        request.deny()
        return True

    def dispatch(self,name,result):
        self.busy.discard(name)
        payload = json.dumps([name,result],allow_nan=False)
        self.view.evaluate_javascript('receive(...'+payload+')',-1,None,None,None,None,None)
        return False

    def work(self,name,fn):
        if name in self.busy:
            return
        self.busy.add(name)
        def run():
            try:
                result = fn()
                json.dumps(result,allow_nan=False)
            except Exception:
                result = {'ok':False,'message':'Unavailable. No action taken. Orders are locked.'}
            GLib.idle_add(self.dispatch,name,result)
        threading.Thread(target=run,daemon=True).start()

    def receive(self,manager,value):
        try:
            request = json.loads(value.get_js_value().to_string())
            action = request['action']
            if action == 'ready':
                self.dispatch('ready',True)
            elif action == 'refresh':
                self.work('snapshot',dashboard.snapshot)
            elif action == 'session':
                self.work('session',forward.status)
            elif action == 'start-hour':
                self.work('notice',forward.launch)
            elif action == 'end-hour':
                current=forward.status()
                if current and current['status']=='running' and request.get('start')==current['start']:
                    (HOME/'state'/f"end-{current['start']}").touch(mode=0o600,exist_ok=True)
                    self.dispatch('notice','Ending this test. No account action will occur.')
            elif action == 'portal':
                subprocess.Popen(['xdg-open','https://accounts.binance.com/en/login'])
                self.dispatch('notice','Binance opens separately. Signing in there does not link this app.')
            elif action == 'telegram':
                self.work('notice',telegram_setup)
            elif action == 'ledger':
                self.work('ledger',dashboard.ledger)
            elif action == 'stop':
                (HOME/'STOP').touch(mode=0o600,exist_ok=True)
                self.dispatch('notice','Emergency lock recorded. Monitoring continues. No order was sent.')
                self.work('snapshot',dashboard.snapshot)
        except Exception:
            self.dispatch('notice','Action unavailable. Trading remains locked.')


if __name__=='__main__':
    app = Window()
    app.window.show_all()
    Gtk.main()
