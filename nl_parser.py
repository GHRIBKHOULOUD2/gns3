import os, json, re, time, requests
from dotenv import load_dotenv

load_dotenv()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY")
# Try these in order. Confirm current free model names in AI Studio.
MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest"]
URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"

SYSTEM = """You convert a network admin's request into JSON. Output JSON only.
Known devices: {devices}
Return: {{"actions": [ ... ]}} where each action is one of:
 {{"action":"set_hostname","device":str,"hostname":str}}
 {{"action":"set_password","device":str,"password":str}}
 {{"action":"set_ip","device":str,"interface":str,"ip":str,"prefix":int}}
 {{"action":"set_gateway","device":str,"gateway":str}}
 {{"action":"create_vlans","count":int|null,"vlans":[{{"id":int,"name":str|null}}]}}
 {{"action":"assign_port","device":str,"port":str,"mode":"access"|"trunk","vlan":int|null}}
 {{"action":"set_routing","device":str,"protocol":"ospf"|"rip"|"static","networks":[str],"area":int|null,"next_hop":str|null}}
Rules: device must be one of the known devices (map "router 1" to R1 if that name exists).
Use only values the user wrote. Missing values are null. Never invent IPs, IDs or passwords.
Text like <PWD1> is a hidden password: copy it exactly. Unknown request: {{"actions":[]}}."""

# ---------- hide passwords from the cloud ----------
PWD_RE = re.compile(r"(password|passwd|pass|pwd)(\s*(?:is|=|:|to)?\s*)(\S+)", re.I)

def mask(text):
    secrets = {}
    def sub(m):
        key = f"<PWD{len(secrets)+1}>"
        secrets[key] = m.group(3)
        return f"{m.group(1)}{m.group(2)}{key}"
    return PWD_RE.sub(sub, text), secrets

def unmask(actions, secrets):
    for a in actions:
        if a.get("password") in secrets:
            a["password"] = secrets[a["password"]]
    return actions

# ---------- Gemini with retry + model fallback ----------
def call_gemini(text, devices):
    last = None
    for model in MODELS:
        for attempt in range(2):
            try:
                r = requests.post(
                    URL.format(model),
                    headers={"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"},
                    json={
                        "systemInstruction": {"parts": [{"text": SYSTEM.format(devices=", ".join(devices))}]},
                        "contents": [{"role": "user", "parts": [{"text": text}]}],
                        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
                    },
                    timeout=15,
                )
                if r.status_code in (429, 500, 503):
                    last = f"{model}: HTTP {r.status_code}"
                    time.sleep(1.5 * (attempt + 1))
                    continue
                r.raise_for_status()
                out = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(out).get("actions", [])
            except Exception as e:
                last = f"{model}: {e}"
                break   # try next model
    raise RuntimeError(last)

# ---------- regex fallback (works offline) ----------
def regex_parse(text, devices):
    actions = []
    dev_re = "|".join(re.escape(d) for d in sorted(devices, key=len, reverse=True)) or r"\S+"
    for part in re.split(r"\band\b|;|\n", text, flags=re.I):
        t = part.strip()
        low = t.lower()
        dm = re.search(rf"\b({dev_re})\b", t, re.I)
        dev = next((d for d in devices if dm and d.lower() == dm.group(1).lower()), None)

        if (m := re.search(r"(?:hostname|name)\s*(?:to|is|=)?\s*(\w[\w-]*)", low)) and dev and "vlan" not in low:
            actions.append({"action": "set_hostname", "device": dev, "hostname": m.group(1)})
        if (m := PWD_RE.search(t)) and dev:
            actions.append({"action": "set_password", "device": dev, "password": m.group(3)})
        if (m := re.search(r"(\d+\.\d+\.\d+\.\d+)\s*/\s*(\d+)", t)) and dev:
            ifc = re.search(r"\b((?:eth|e|fa|gi|ge)[\w/.-]*\d)\b", low)
            actions.append({"action": "set_ip", "device": dev,
                            "interface": ifc.group(1) if ifc else None,
                            "ip": m.group(1), "prefix": int(m.group(2))})
        if "vlan" in low and re.search(r"\b(create|add|make)\b", low):
            m = re.search(r"(\d+)\s*vlans?\b", low)
            ids = [int(x) for x in re.findall(r"\d+", low[low.find("vlan"):])]
            actions.append({"action": "create_vlans",
                            "count": int(m.group(1)) if m else None,
                            "vlans": [] if m else [{"id": i, "name": None} for i in ids]})
        if "ospf" in low and dev:
            actions.append({"action": "set_routing", "device": dev, "protocol": "ospf",
                            "networks": re.findall(r"\d+\.\d+\.\d+\.\d+/\d+", t), "area": 0, "next_hop": None})
    return actions

def parse(text, devices):
    masked, secrets = mask(text)
    try:
        return unmask(call_gemini(masked, devices), secrets)
    except Exception as e:
        print("[nl_parser] Gemini unavailable, using regex:", e)
        return regex_parse(text, devices)