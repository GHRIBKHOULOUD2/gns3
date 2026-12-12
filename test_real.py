import json
from real_lab import RealLab

lab = RealLab()
print(json.dumps(lab.topology(), indent=2))
print(json.dumps(lab.state(), indent=2))
print(lab.verify())