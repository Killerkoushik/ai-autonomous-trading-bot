"""Exercise the packaged app with a disposable, empty credential marker directory."""
import sys
from pathlib import Path
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import desktop
from desktop import Gtk, GLib, WebKit2

profile = tempfile.TemporaryDirectory()
desktop.broker.PRIVATE = Path(profile.name)
# No account connection or credential prompts are allowed in the live view.
def forbid(*args):
    raise AssertionError('Unexpected network or private lookup')


desktop.broker.private_pair = forbid
desktop.broker.get_json = forbid
desktop.forward.DB = Path(profile.name)/'check.sqlite3'
app = desktop.Window()
view = app.view
done = False
failed = False
steps = [
    ('live', '''!$('workspace').hidden && $('content').innerText.includes('Start one-hour test') && !document.querySelector('input[type=password]')'''),
    (None,"document.querySelectorAll('.watch tbody tr').length===data.watchlist.length && data.last.markets.length===data.watchlist.length"),
    (None,"goto('Overview');true"),
    ('dashboard',"!$('workspace').hidden && $('content').innerText.includes('Market overview')"),
    (None,"goto('AI team');$('content').innerText.includes('Shield')"),
    (None,"goto('Research');document.querySelector('[data-action=interval60]').click();interval===60"),
    ('research', "$('study-pair').options.length===6 && document.querySelectorAll('.study:first-of-type tbody tr').length===6 && interval===60"),
    (None, '''$('study-pair').value='ETHUSDT';$('study-pair').dispatchEvent(new Event('change',{bubbles:true}));studyPair==='ETHUSDT' && $('content').innerText.includes('ETH / USDT · Annual results') && !document.querySelector('[data-action=trades]')'''),
    (None, '''document.querySelector('[data-action="pair-BTCUSDT"]').click();studyPair==='BTCUSDT' && interval===60'''),
    (None,"document.querySelector('[data-action=trades]').click();true"),
    (None,"historyRows?.length>0 && $('content').innerText.includes('UTC')"),
    (None,"goto('Coordinator');ask('why blocked?');$('content').innerText.includes('zero drawdown')"),
    (None,"goto('Safety');$('content').innerText.includes('Emergency')||$('content').innerText.includes('emergency')"),
    (None,"$('accountButton').dataset.action==='portal'"),
    ('reload',None),
    (None,"!$('workspace').hidden && tab==='Live test' && data.checks>=0"),
]


def stop(reason):
    global failed
    failed = True
    print('UI validation failed',reason,flush=True)
    Gtk.main_quit()
    return False


def snap(view,result,name):
    try:
        view.get_snapshot_finish(result).write_to_png('/tmp/spot-'+name+'.png')
        GLib.timeout_add(100,advance)
    except Exception as e:
        stop(type(e).__name__)


def evaluate(view,result,name):
    try:
        if not view.evaluate_javascript_finish(result).to_boolean():
            return stop('Step '+str(len(steps))+' left. '+str(name))
        if name:
            view.get_snapshot(WebKit2.SnapshotRegion.VISIBLE, WebKit2.SnapshotOptions.NONE,None,snap,name)
        else:
            GLib.timeout_add(280,advance)
    except Exception as e:
        stop(str(e))


def advance():
    global done
    if not steps:
        done=True
        Gtk.main_quit()
        return False
    name,code=steps.pop(0)
    if name=='reload':
        view.load_html(desktop.page(),None)
        GLib.timeout_add(1300,advance)
        return False
    view.evaluate_javascript(code,-1,None,None,None,evaluate,name)
    return False


app.window.show_all()
GLib.timeout_add(2400,advance)
GLib.timeout_add(24000,lambda:stop('timeout'))
Gtk.main()
if failed or not done:
    raise SystemExit(1)
print('Passed no-key launch, live test view, six other views and return to live test.')
