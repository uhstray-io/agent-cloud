"""Text to the key names Proxmox `sendkey` takes, one name per character (recover-vm-guest.yml).

Proxmox `PUT /nodes/{node}/qemu/{vmid}/sendkey` takes `key`, "The key (qemu monitor encoding)", one key
per call. The names are QEMU's QKeyCode enum (qapi/ui.json, QEMU v8.2.2, lines 957-980): a lowercase
letter or a digit is its own name; the rest are mapped below. Only the characters the fixed repair line
needs are mapped. Any other character raises, so a run with an unmapped character fails before the
first key is sent and never types part of a line.
"""

from ansible.errors import AnsibleFilterError

_PLAIN = "abcdefghijklmnopqrstuvwxyz0123456789"
_NAMED = {".": "dot", "-": "minus", "/": "slash", " ": "spc", ";": "semicolon", "\n": "ret"}


def qemu_sendkeys(text):
    """The QKeyCode names that type `text`, in order. "\\n" is Enter (`ret`)."""
    keys = []
    for char in str(text):
        if char in _PLAIN:
            keys.append(char)
        elif char in _NAMED:
            keys.append(_NAMED[char])
        else:
            raise AnsibleFilterError(f"no QEMU key name for {char!r}; nothing was typed")
    return keys


class FilterModule:
    def filters(self):
        return {"qemu_sendkeys": qemu_sendkeys}
