from nl_parser import parse
from nl_planner import build_proposals

devices = ["R1", "R2", "SW1", "PC1", "PC2"]   # later: read from your .gns3 file
state = {"vlans_in_use": [1, 10]}

tests = [
    "create 2 vlans",
    "set hostname of R1 to Router-HQ and password to cisco123",
    "give R1 eth0 10.0.0.1/24",
    "enable ospf on R2 for 10.0.0.0/24",
    "set hostname of R9 to test",
]
for t in tests:
    print("\nTEXT:", t)
    for p in build_proposals(parse(t, devices), devices, state):
        print("  ", p)