"""Apply the reviewed input fix to the pinned client and register XFCE controls."""
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree

client = Path('/usr/share/selkies/web/selkies-core.js')
source = client.read_bytes()
if sha256(source).hexdigest() != '1d44d9249ee9e49da1c0afbe3b08f817f438aaf3cb8350d6e9792070707c6eeb':
    raise ValueError('review Selkies input handling before upgrading')
# Absolute button edges use the reliable stream. A coalesced move may still be
# in flight on the other stream. Send the position with the prior button mask
# on the reliable stream before pressing. Relative, wheel and pen are unchanged.
edge = b'else this._sendPointer([`m`,f,p,this.buttonMask,0],!1);for(let e of t.reverse())'
fix = (b'else {if(i&&d)this._sendPointer([`m`,f,p,this.buttonMask&~d,0],!1);'
       b'this._sendPointer([`m`,f,p,this.buttonMask,0],!1)}for(let e of t.reverse())')
if source.count(edge) != 1:
    raise ValueError('unexpected pointer dispatch')
client.write_bytes(source.replace(edge, fix))

path = Path('/etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-keyboard-shortcuts.xml')
tree = ElementTree.parse(path)
defaults = tree.find("./property[@name='commands']/property[@name='default']")
# XFWM already owns Ctrl+Alt+D. Registering it again cancels the first action.
ElementTree.SubElement(defaults, 'property', name='<Primary><Alt>b', type='string',
                       value='/usr/local/bin/desktop restore')
tree.write(path, encoding='UTF-8', xml_declaration=True)

# The unprivileged session has no system power manager or host audio service.
panel = Path('/defaults/xfce/xfce4-panel.xml')
tree = ElementTree.parse(panel)
plugins = tree.find("./property[@name='plugins']")
ids = tree.find(".//property[@name='plugin-ids']")
for index in (8, 11, 13):
    plugins.remove(plugins.find(f"./property[@name='plugin-{index}']"))
    ids.remove(ids.find(f"./value[@value='{index}']"))
plugins.find("./property[@name='plugin-14']").set('value', 'showdesktop')
tree.write(panel, encoding='UTF-8', xml_declaration=True)
