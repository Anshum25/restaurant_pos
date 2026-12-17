Sample delivery-app orders in the Grubtech POS webhook format (what Grubtech posts to /grubtech/orders for
HungerStation, Jahez and Keeta). Used by the order replay tool (channels/replay.py) and by tests/test_grubtech_core.py.

They are illustrative fixtures built from grubtech_core.normalize's expected shape, not captured live traffic.
SAMPLE-DISH-n item ids are replaced with real dishes of the outlet when an admin loads a sample in the POS.
The Jahez sample carries a masked phone number, as platforms often do: no customer record is made from it.
