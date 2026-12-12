import ipaddress

def next_free_ids(count, used, start=20, step=10):
    ids, v = [], start
    while len(ids) < count:
        if v not in used and 1 < v < 4095:
            ids.append(v)
        v += step
    return ids

def build_proposals(actions, devices, state):
    """devices: list of names from the .gns3 file. state: real values read from devices."""
    out = []
    for a in actions:
        kind, dev = a.get("action"), a.get("device")

        if kind != "create_vlans" and dev not in devices:
            out.append({"error": f"Unknown device '{dev}'. Known: {', '.join(devices)}"})
            continue

        if kind == "set_hostname" and a.get("hostname"):
            out.append({"page": "identity", "device": dev, "fields": {"hostname": a["hostname"]}})

        elif kind == "set_password" and a.get("password"):
            out.append({"page": "identity", "device": dev, "fields": {"password": a["password"]}})

        elif kind == "set_ip":
            try:
                ipaddress.ip_interface(f"{a['ip']}/{a['prefix']}")
            except Exception:
                out.append({"error": f"Invalid IP {a.get('ip')}/{a.get('prefix')} for {dev}"})
                continue
            out.append({"page": "ip", "device": dev,
                        "fields": {"interface": a.get("interface"), "ip": a["ip"], "prefix": a["prefix"]}})

        elif kind == "set_gateway" and a.get("gateway"):
            out.append({"page": "ip", "device": dev, "fields": {"gateway": a["gateway"]}})

        elif kind == "create_vlans":
            used = set(state.get("vlans_in_use", []))
            given = [v["id"] for v in a.get("vlans", []) if v.get("id")]
            ids = given or next_free_ids(a.get("count") or 1, used)
            out.append({"page": "switching",
                        "fields": {"vlans": [{"id": i, "name": f"VLAN{i}"} for i in ids]}})

        elif kind == "assign_port":
            out.append({"page": "switching", "device": dev,
                        "fields": {"port": a.get("port"), "mode": a.get("mode"), "vlan": a.get("vlan")}})

        elif kind == "set_routing":
            out.append({"page": "routing", "device": dev,
                        "fields": {"protocol": a.get("protocol"), "networks": a.get("networks") or [],
                                   "area": 0 if a.get("area") is None else a["area"],
                                   "next_hop": a.get("next_hop")}})
        else:
            out.append({"error": f"Missing details for action '{kind}'"})
    return out