"""real_lab.py - connects the Configo agent to the real GNS3 lab."""
import copy
import json
import re
import time

import apply_config as ac
import confico_core as core
from console import run_show
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
SECRET = re.compile(r"(?im)^(\s*(?:enable\s+)?password\s+)\S+")   # hide passwords from the LLM

DRY = {"identity": core.set_identity, "ips": core.set_ips,
       "vlans": lambda s, d: core.set_vlans(s, d["device"], d["vlans"], d["ports"]),
       "ospf": core.set_ospf}
LIVE = {"identity": ac.apply_identity, "ips": ac.apply_ips,
        "vlans": ac.apply_vlans, "ospf": ac.apply_ospf}


class RealLab:
    def __init__(self, project="test1"):
        self.project = project
        self.st = core.import_topology(project=project)          # live topology from GNS3
        self.kinds = {n["name"]: core.kind(n) for n in self.st["topology"]["nodes"]}
        self._cur = None                                          # cache of real device values

    def _current(self):
        if self._cur is None:
            self._cur = ac.read_current(self.st)                  # also fills st["baseline"]
        return self._cur

    # ---------------- reading ----------------
    def topology(self):
        topo = self.st["topology"]
        switch_ports, attached = {}, {}
        for link in topo["links"]:
            a, b = [e.split(":", 1) for e in link.split(" <-> ")]
            for dev, iface in (a, b):
                if self.kinds.get(dev) == "switch":
                    switch_ports.setdefault(dev, []).append(iface)
            for x, y in ((a, b), (b, a)):
                if self.kinds.get(x[0]) == "pc" and self.kinds.get(y[0]) == "switch":
                    attached[x[0]] = f"{y[0]}:{y[1]}"
        return {"devices": dict(self.kinds), "links": topo["links"],
                "switch_ports": switch_ports, "pc_attached_to": attached,
                "node_status": {n["name"]: n["status"] for n in topo["nodes"]}}

    def state(self):
        cur = self._current()
        switches = {}
        for dev, kd in self.kinds.items():
            if kd == "switch":
                try:
                    switches[dev] = ac.read_vlans(self.st, dev)
                except Exception as e:
                    switches[dev] = {"error": str(e)}   
        return { "hostnames": {k: ANSI.sub("", v) for k, v in cur["hostnames"].items()},
                "ips": {k.replace("|", " "): v["ip"] for k, v in cur["ips"].items()},
                "gateways": {k.replace("|", " "): v["gateway"] for k, v in cur["ips"].items() if v["gateway"]},
                "switches": switches, "read_errors": cur["errors"]}

    def show(self, device, command):
        if self.kinds.get(device) == "switch":
            return "Open vSwitch has no show commands here. Real VLAN/port state: " + json.dumps(ac.read_vlans(self.st, device))
        return SECRET.sub(r"\1****", run_show(device, command, self.project))

    def ping(self, src, dst_ip):
        out = run_show(src, f"ping {dst_ip}", self.project)
        return {"success": "bytes from" in out, "output": out[-300:]}

    def verify(self):
        cur, res = self._current(), {}
        for r, kd in self.kinds.items():                          # OSPF first: pings depend on it
            if kd == "router" and re.search(r"^router ospf\b", run_show(r, "show running-config", self.project), re.M):
                end, ok = time.time() + 60, False                 # OSPF can need up to a minute
                while not ok and time.time() < end:
                    ok = "Full" in run_show(r, "show ip ospf neighbor", self.project)
                    if not ok:
                        time.sleep(5)
                res[f"{r}: OSPF neighbor Full"] = ok
        pc_ip = {k.split("|")[0]: v["ip"].split("/")[0] for k, v in cur["ips"].items()
                 if self.kinds.get(k.split("|")[0]) == "pc"}
        for a in pc_ip:
            for b, ip in pc_ip.items():
                if a != b:
                    res[f"{a}->{b} ({ip})"] = self.ping(a, ip)["success"]
        return res

    # ---------------- turning agent changes into your page rows ----------------
    def _build(self, changes):
        cur, cabled = self._current(), set(core._ends(self.st))
        errors, ident, sw, ospf, touched_ips = [], {}, {}, [], False
        ips = {k: dict(v) for k, v in cur["ips"].items() if tuple(k.split("|")) in cabled}

        for n, c in enumerate(changes, 1):
            t, d = c.get("type"), c.get("device")
            if d not in self.kinds:
                errors.append(f"change {n}: unknown device '{d}'. Known: {list(self.kinds)}")
                continue
            if t in ("set_hostname", "set_password"):
                row = ident.setdefault(d, {"device": d, "hostname": cur["hostnames"].get(d, ""), "password": ""})
                if t == "set_hostname":
                    row["hostname"] = c.get("hostname") or ""
                else:
                    row["password"] = c.get("password") or ""
            elif t == "set_ip":
                if not (c.get("interface") and c.get("ip") and c.get("prefix")):
                    errors.append(f"change {n}: set_ip needs interface, ip and prefix")
                    continue
                key, gw = f'{d}|{c["interface"]}', c.get("gateway")
                ips[key] = {"ip": f'{c["ip"]}/{c["prefix"]}',
                            "gateway": ips.get(key, {}).get("gateway", "") if gw is None else gw}
                touched_ips = True
            elif t in ("create_vlan", "assign_port"):
                e = sw.setdefault(d, {"vlans": {}, "ports": []})
                if t == "create_vlan":
                    e["vlans"][c.get("vlan_id")] = c.get("vlan_name") or ""
                else:
                    ids = (c.get("vlan_ids") or []) if c.get("mode") == "trunk" else [c.get("vlan_id")]
                    e["ports"].append({"interface": c.get("port"), "mode": c.get("mode"),
                                       "vlan_id": ",".join(str(i) for i in ids)})
            elif t == "set_ospf":
                ospf.append({"device": d, "process_id": c.get("process_id") or 1,
                             "area": 0 if c.get("area") is None else c["area"],
                             "networks": c.get("networks") or []})
            else:
                errors.append(f"change {n}: unsupported type '{t}'")

        if ident:                                                 # include everyone so duplicate hostnames are caught
            for dev, h in cur["hostnames"].items():
                ident.setdefault(dev, {"device": dev, "hostname": h, "password": ""})
        vlan_data = []
        for dev, e in sw.items():
            try:
                vlans = {int(v["id"]): v["name"] for v in ac.read_vlans(self.st, dev)["vlans"]}
            except Exception as ex:
                errors.append(f"{dev}: cannot read VLANs ({ex})")
                continue
            vlans.update(e["vlans"])
            vlan_data.append({"device": dev, "ports": e["ports"],
                              "vlans": [{"id": i, "name": nm} for i, nm in vlans.items()]})
        return {"errors": errors, "ident": list(ident.values()), "vlans": vlan_data, "ospf": ospf,
                "ips": [{"device": k.split("|")[0], "interface": k.split("|")[1], **v} for k, v in ips.items()]
                       if touched_ips else []}

    def _go(self, st, plan, fn):
        errors, applied = [], []
        st["ips"] = {k: dict(v) for k, v in self._current()["ips"].items()}   # routing checks need the IPs

        def step(name, res):
            errors.extend(f"{name}: {e}" for e in res["errors"])
            applied.extend(x for x in res.get("applied", []) if x not in applied)
            return res["ok"]

        if plan["ident"] and not step("identity", fn["identity"](st, plan["ident"])):
            return errors, applied
        if plan["ips"] and not step("ip", fn["ips"](st, plan["ips"])):
            return errors, applied
        for data in plan["vlans"]:
            if not step("switching", fn["vlans"](st, data)):
                return errors, applied
        if plan["ospf"] and not step("ospf", fn["ospf"](st, plan["ospf"])):
            return errors, applied
        return errors, applied

    def validate(self, changes):                                  # dry run on a COPY of the state
        plan = self._build(changes)
        return plan["errors"] or self._go(copy.deepcopy(self.st), plan, DRY)[0]

    def apply_plan(self, changes):                                # called only after human approval
        plan = self._build(changes)
        if plan["errors"]:
            return {"ok": False, "errors": plan["errors"]}
        errors, applied = self._go(self.st, plan, LIVE)
        self._cur = None                                          # force a fresh read next time
        return {"ok": not errors, "errors": errors, "devices_changed": applied}