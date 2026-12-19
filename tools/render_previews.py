"""Generate static, bilingual FR27 previews from the validated route registry.
Run with Python Playwright + Chromium. No network, photos, live polling estimates or third-party fonts.
"""
import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import struct
from playwright.sync_api import sync_playwright


def brief(row):
    fr = row["language"] == "fr"
    def tr(a, b):
        return a if fr else b
    family, kind = row["family"], row["kind"]
    title = row["title"].split(" | ")[0]
    label, color, lead, note = {
        "core": ("SIGNAL LAB", "#58dfff", tr("Présidentielle française 2027", "French presidential election 2027"), tr("Sondages, candidats et médias", "Polls, candidates and media coverage")),
        "analysis": (tr("ANALYSES", "ANALYSIS"), "#b6a0ff", tr("La présidentielle en analyses", "France 2027 in depth"), tr("Études et graphiques à citer", "Research and charts to cite")),
        "candidates": (tr("CANDIDATS", "CANDIDATES"), "#43deed", tr("Candidats suivis", "Candidate directory"), tr("Profils et sources", "Profiles and sources")),
        "agenda": (tr("CAMPAGNE", "CAMPAIGN"), "#ffbf67", tr("Agenda de campagne", "Campaign agenda"), tr("Thèmes et sources", "Themes and sources")),
        "issues": (tr("ENJEUX", "ISSUES"), "#adabff", tr("Les enjeux de 2027", "Election issues"), tr("Couverture médiatique", "Media coverage")),
        "polls": (tr("SONDAGES", "POLLING"), "#59d6ff", tr("Les sondages de la présidentielle", "French presidential polls"), tr("Études, scénarios et sources", "Studies, scenarios and sources")),
    }[family]
    if kind.startswith("candidate-"):
        label = tr("DOSSIER", "PROFILE")
        lead = title.split(" — ")[0]
        note = tr("Parcours et sources", "Background and sources") if kind == "candidate-archive" else tr("Sondages et visibilité médiatique", "Polls and media coverage")
    if kind == "poll-wave":
        pollster, dates, base = title.split(" — ")
        lead = pollster.removeprefix("Sondage présidentiel ").removesuffix(" Presidential Poll")
        note = dates
        label += "  /  " + base
    if kind == "poll-source-evidence":
        label = tr("DOCUMENT", "EVIDENCE")
        parts = title.split(" · ")
        lead, note = " · ".join(parts[:-2]), parts[-2]
    if family in ("agenda", "issues"):
        if "detail" in kind:
            lead = title.removeprefix("Historique — ").split(" — ")[0]
        if "history" in kind:
            label += tr("  /  HISTORIQUE", "  /  HISTORY")
    return dict(label=label, color=color, lead=lead, note=note, lang=row["language"].upper(),
                analysis=family == "analysis")


DRAW = """({label, color, lead, note, lang, analysis}) => {
  const canvas = document.createElement("canvas");
  canvas.width = 1200; canvas.height = 630;
  const g = canvas.getContext("2d");
  g.fillStyle = "#051321"; g.fillRect(0,0,1200,630);
  const line = (x,y,w,h,c) => {g.fillStyle=c;g.fillRect(x,y,w,h)};
  const set = (size, weight=700) => g.font=weight+" "+size+"px Arial, sans-serif";
  const text=(s,x,y,c="#f2f7ff")=>{g.fillStyle=c;g.fillText(s,x,y)};
  const fit=(s,max,w,min=31)=>{
    let n=max;
    for(set(n);g.measureText(s).width>w;set(--n)) if(n<=min)throw Error(s);
  };
  line(0,0,1200,10,color);
  for(let i=0;i<4;i++){
    g.beginPath();g.lineWidth=16;g.strokeStyle=i===0?color:"#163852";
    g.arc(1088,320,55+i*46,-Math.PI*.9,-Math.PI*.5);g.stroke();
    g.beginPath();g.arc(1088,320,55+i*46,Math.PI*.1,Math.PI*.5);g.stroke();
  }
  g.fillStyle=color;g.beginPath();g.arc(1088,320,14,0,2*Math.PI);g.fill();
  if (analysis) {
    set(42);text("France 2027 Signal Lab",62,92,color);
  } else {
    set(50);text("FR27",62,92,color);
    set(35);text("FRANCE 2027 SIGNAL LAB",224,90);
  }
  set(35);text(lang,1084,90,color);
  line(62,124,1076,2,"#2b5067");
  fit(label,38,860);text(label,64,195,color);
  let lines=[];
  for(let size=100;size>=48;size-=2){
    set(size);lines=[""];
    for(const word of lead.split(" ")){
      const s=(lines.at(-1)+" "+word).trim();
      if(g.measureText(s).width<=838)lines[lines.length-1]=s;else lines.push(word);
    }
    if(lines.length<=2&&lines.every(s=>g.measureText(s).width<=838)){
      lines.forEach((s,i)=>text(s,58,lines.length===1?347:299+i*size*1.04));break;
    }
    if(size===48)throw Error(lead);
  }
  fit(note,45,1000);text(note,64,480,"#c6e1f2");
  line(62,525,1076,2,"#2b5067");
  set(35);text("france2027.app",64,588);
  line(1024,564,38,12,"#428eff");line(1062,564,38,12,"#f7fbff");line(1100,564,38,12,"#ff6377");
  return canvas.toDataURL('image/png').split(',')[1];
}"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dest", type=Path)
    ap.add_argument("--registry", type=Path, default=Path("route_registry.json"))
    ap.add_argument("--include-dashboard", action="store_true",
                    help="Stage home and polling hub samples outside the scheduled cover workflow")
    args = ap.parse_args()
    args.dest.mkdir(parents=True, exist_ok=True)
    rows = json.loads(args.registry.read_text("utf8"))["routes"]
    result = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        p = browser.new_page()
        p.route("**/*", lambda route: route.abort())
        for row in rows:
            if row["kind"] in {"analysis-article", "introduction"}:
                continue  # Preserve the approved covers
            if not args.include_dashboard and row["path"] in ("/", "/en/", "/sondages/", "/en/sondages/"):
                continue
            b = brief(row)
            raw = base64.b64decode(p.evaluate(DRAW, b))
            assert struct.unpack(">II", raw[16:24]) == (1200, 630)
            digest = sha256(raw).hexdigest()
            name = row["family"] + "-" + row["language"] + "-" + digest[:16] + ".png"
            (args.dest / name).write_bytes(raw)
            brand = "France 2027 Signal Lab" if b["analysis"] else "FR27"
            result[row["path"]] = dict(file=name, sha256=digest, title=row["title"],
                                      alt=brand + " · " + " · ".join(b[k] for k in ("label","lead","note")))
        browser.close()
    (args.dest / "cards.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", "utf8", newline="\n")
    print(len(result), "route previews,", len({i['file'] for i in result.values()}), "distinct images")


if __name__ == "__main__":
    main()
