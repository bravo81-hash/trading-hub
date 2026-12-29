"""One hub, two computers (N21, 30 Dec 2026). Exactly one computer runs the hub; the other waits, keeps the newest copy of
everything, and takes over when the first goes silent or hands over. What they share is an encrypted copy in the private
GitHub repository the phone copy uses, so the two never have to be on at the same time. Off until `data/twin.json` exists.

  store.py    the shared place: who has the hub, each computer's own note, and the encrypted files
  copies.py   what goes into a copy, how it is made small, and how it is put back
  role.py     this computer's own note: its name, whether it has the hub now
  keeper.py   on the computer with the hub: "I'm here" once a minute, a new copy when something changed, stepping down
  waiter.py   on the other one: keeps the copy, decides when to take over
  waiting.py  the small page the waiting computer shows
"""
