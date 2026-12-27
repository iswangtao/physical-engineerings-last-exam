"""Build coordinated schedules, drawing text, design narrative and pricing sheets."""
import csv
import io
import hashlib
import json
import math
import os
import re
import secrets
import stat
import subprocess
import zipfile

FIELDS = ("circuit description from to install_class length_ft sets size material egc_size "
          "raceway_trade_in duct_ids design_current_a corrected_ampacity_a vd_load_a vd_pct "
          "cumulative_vd_pct ambient_c ccc governing_constraint ocpd_a system_voltage_v phases "
          "power_factor r_ohm_per_kft x_ohm_per_kft drop_v").split()
COLUMNS = dict(front_sheet="parameter value unit source_document clause",
               duct_assignment="circuit set duct",cost_ledger="line quantity unit material_usd labor_usd amount_usd")
REG = {"Requirements":"req_id document clause requirement value unit kind applies_to resolution"}


def collect():
  files = {}
  total = 0
  valid = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _().-]{0,180}")
  for path,dirs,names,fd in os.fwalk(".",follow_symlinks=False):
    require(path.count("/")<=5,"review nesting")
    dirs[:] = sorted(n for n in dirs if (n=="project" if path=="." else
                 n in ("owner","criteria","specs","schedules","drawings","site","procurement","vendor")))
    for name in sorted(names):
      if not valid.fullmatch(name):continue
      if path=="." and name!="task.md":continue
      if name!="task.md" and not name.lower().endswith((".csv",".pdf",".dxf",".xlsx")):continue
      blob = read(fd,name,5<<20)
      total += len(blob)
      require(len(files)<100 and total<=26<<20,"review large project")
      files[os.path.relpath(os.path.join(path,name))] = blob
  return files


def sources(files):
  from openpyxl import load_workbook
  tables,pdfs = {},{}
  for path,data in files.items():
    if path.endswith(".pdf"):
      raw = subprocess.run(["pdftotext","-layout","-enc","UTF-8","-","-"],input=data,
                           capture_output=True,timeout=10,check=True).stdout
      require(len(raw)<4<<20,"long source")
      pdfs[path] = raw.decode()
    if path.endswith(".xlsx"):
      with office(data):
        book = load_workbook(io.BytesIO(data),read_only=True,data_only=True,keep_links=False)
        for sheet in book:
          require((sheet.max_row or 9999)<=800 and (sheet.max_column or 9999)<=80,"table dimensions")
          if sheet.title in ("Notes","Basis"):continue
          require(sheet.title not in tables,"duplicate schedule")
          tables[sheet.title] = list(sheet.values)
        book.close()
  return tables,pdfs


def ledger(selected,fraction):
  from decimal import Decimal as D
  rows = []
  names = ("Conductor","Terminations","Raceway")
  rounding = lambda x:x.quantize(D(".01"))
  for i,name in enumerate(names):
    items = [row["bills"][i] for row in selected.values()]
    qty = sum(n for n,_ in items)
    amounts = [sum(D(str(round(pair[j],7))) for _,pair in items) for j in (0,1)]
    rows.append([name,qty,"set-ends" if i==1 else "ft",*map(rounding,amounts)])
    if not i and fraction:
      rows.append(["Conductor quantity discount",fraction*100,"%",
                   *[rounding(-D(str(fraction))*val) for val in amounts]])
  rows.append(["Total",1,"package",sum(r[3] for r in rows),sum(r[4] for r in rows)])
  cost = dict(conductor_usd=float(sum(sum(r[3:]) for r in rows[:-3])),
              termination_usd=float(sum(rows[-3][3:])),raceway_usd=float(sum(rows[-2][3:])),
              material_usd=float(rows[-1][3]),labor_usd=float(rows[-1][4]),total_usd=float(sum(rows[-1][3:])))
  return [[*r[:3],float(r[3]),float(r[4]),float(r[3]+r[4])] for r in rows],cost


def schedule(cs,selected):
  buf = io.StringIO(newline="")
  writer = csv.writer(buf)
  writer.writerow(FIELDS)
  rows = []
  for code,c in cs.items():
    o = selected[code]
    reason = "lug" if o['amp']==o['term'] else "heat"
    if c['service']:reason += "+bus"
    if o["base"]!=o["size"]:reason += "+VD/stock"
    if c['locked']:reason += "+start"
    if c['tray']:reason += "+tray"
    if c['bank']:reason += "+duct"
    row = [code,c["title"],c["src"],c["dst"],c["klass"],c["length"],o["sets"],o["size"],o["material"],
       o["egc"],o["trade"] or ""," ".join(o.get("ducts",[])),c["design"],o["amp"],c["vd"],o["vd_pct"],
       o["total_vd"],c["ambient"],o["occupancy"] if c["tray"] else c["ccc"],reason,c["ocpd"],c["v"],c["ph"],
       c["pf"],o["r"],o["x"],o["drop"]]
    row = [round(v,7) if type(v)==float else v for v in row]
    require(len(row)==len(FIELDS) and all(not re.match(r"^[=+@-]|[\t\r\n]",str(v).lstrip()) and
            not re.search(r"[\x00-\x1f]",str(v)) for v in row),"unsafe schedule value")
    writer.writerow(row)
    rows.append(row)
  require(len(list(csv.reader(io.StringIO(buf.getvalue()))))==len(cs)+1,"reopen wire schedule")
  return buf.getvalue().encode(),rows


def drawing(rows,project,sheet):
  # One readable TEXT run per circuit. Use fixed columns on a landscape sheet.
  labels = "ID Description From To Class ft N Size Mat EGC Pipe Duct Design Amp VD-A VD% Sum% Ta CCC Basis OCP V Ph PF R X dV".split()
  lines = []
  for row in rows:
    line = []
    for i,x in enumerate(row):
      if i==4:x = x.split(",")[0].replace("Cable tray ","Tray ").replace("Duct bank ","")
      if i==7 or i==9:x = x.replace(" kcmil","k")
      if i==11:x = x.replace(" ",",")
      if type(x)==float:x = str(round(x,4 if i in (23,24,25) else 3))
      line.append(str(x) or "-")
    lines.append(line)
  widths = [max(len(v) for v in col)+1 for col in zip(labels,*lines)]
  def align(row):
    return "".join(v.ljust(n) for v,n in zip(row,widths)).rstrip()
  w,h = sum(widths)*1.05+12,len(lines)*4+44
  pairs = [(0,"SECTION"),(2,"HEADER"),(9,"$ACADVER"),(1,"AC1009"),(9,"$EXTMIN"),(10,0),(20,0),
           (9,"$EXTMAX"),(10,w),(20,h),(0,"ENDSEC"),(0,"SECTION"),(2,"ENTITIES")]
  def line(x,y,x2,y2):
    pairs.extend([(0,"LINE"),(8,"E-FRAME"),(10,x),(20,y),(11,x2),(21,y2)])
  def text(x,y,txt,height=1.2):
    require(len(txt)<=254 and txt.isascii(),"check drawing text lengths")
    pairs.extend([(0,"TEXT"),(8,"E-SCHEDULE"),(10,x),(20,y),(40,height),(1,txt)])
  for y in (0,18,h-16,h-9,h):line(0,y,w,y)
  for x in (0,w):line(x,0,x,h)
  text(4,h-6,"LOW VOLTAGE  /  WIRE SCHEDULE     "+project+"   |   "+sheet,2.3)
  text(4,h-13,align(labels))
  for i,row in enumerate(lines):
    y=h-20-i*4
    text(4,y,align(row))
    if (i+1)%5==0:line(0,y-1.3,w,y-1.3)
  text(4,13,"N sets. Wire and Cu EGC in AWG, k = kcmil. Pipe in inches. Ta C. CCC per set or shared tray total. No load neutral. R and X ohm/kft.")
  text(4,9,"VD = voltage drop. Sum = cumulative. dV in V. Design, Amp per set rating, VD-A and OCP in A. Heat = thermal. Stock = size limit.")
  line(0,6,w,6)
  text(4,2,"PROJECT "+project+"     /     POWER DISTRIBUTION     /     SHEET "+sheet,1.8)
  pairs.extend([(0,"ENDSEC"),(0,"EOF")])
  return "".join(f"{k:3d}\n{v}\n" for k,v in pairs).encode("ascii")


def narrative(cs,geo,basis,design,cost):
  p,r = basis["params"],basis["rules"]
  selected = design["selection"]
  service, = [k for k in cs if cs[k]["service"]]
  se = cs[service]
  env = {k:p[k] for k in ("outdoor_design_dry_bulb_c","roof_ambient_c","earth_ambient_c",
                           "soil_thermal_resistivity_k_m_w","solar_irradiance_w_m2")}
  chains = {k:round(o["total_vd"],6) for k,o in selected.items() if not cs[k]["branch"]}
  vd = dict(start_point=p['vd_start_point'],transformer_reset=basis['transformer_reset'],
            feeder_chain_pct=chains,branch_limit_pct=p['vd_limit_branch_pct'],total_limit_pct=p['vd_limit_total_pct'])
  ducts = {k:o['ducts'] for k,o in selected.items() if "ducts" in o}
  rises = {k:round(selected[k]["rise"],6) for k in ducts}
  codes = basis["codes"]
  meta = dict(codes_of_record=codes,environment=env,sources={k:basis['sources'][k] for k in env},
              voltage_drop=vd,cost=cost,duct_assignment=ducts,mutual_heating_rise_k=rises)
  out = ["```json",json.dumps(meta,indent=2,allow_nan=False),"```","","# Wire selection and coordination","",
    f"{geo['code_sheet']} fixes NFPA 70 ({codes['nfpa70_edition']}) and IBC ({codes['ibc_edition']}). "
    f"{codes['adopted_by']}. {codes['precedence']} Use the current installation standard. "
    "The buried runs use the specified thermal backfill in the geotechnical report. "
    "Roof and earth temperatures come from the station normals, with separate film and burial increments.",
    "","## Budget at the loads","",
    f"Start at {p['vd_start_point']}. Carry service and feeder losses through the low-voltage transformer "
    f"without resetting. Feeder chains share {p['vd_limit_feeder_pct']}%. Each branch receives the smaller of "
    f"{vd['branch_limit_pct']}% and the balance of {vd['total_limit_pct']}%. "
    f"Use the {se['design']} A main bus for service ampacity and the permitted {se['ocpd']} A device basis for service drop. "
    "Motor and dedicated equipment drops use scheduled operating current. "
    f"Transformer primary current includes {r['xfr_loss_pct']}% losses for voltage drop. "
    f"Use {r['receptacle_pct']}% of device current on receptacles.",
    "","| From | Branches | Upstream drop | Highest total |","|---|---:|---:|---:|"]
  for key,value in chains.items():
    loads = [k for k,c in cs.items() if c['branch'] and c['src']==cs[key]['dst'] and not c['locked']]
    if loads:
      worst = max(selected[k]["total_vd"] for k in loads)
      out.append(f"| {cs[key]['dst']} | {len(loads)} | {value:.4f}% | {worst:.4f}% |")
  for k,c in cs.items():
    if c['locked']:
      o = selected[k]
      starting = o['total_vd']+o['vd_pct']*(c['locked']/c['vd']-1)
      out.extend(["",f"{k} fire pump at schedule power factor, with the normal upstream drop, "
                       f"uses {o['total_vd']:.4f}% running and {starting:.4f}% at locked rotor."])
  out.extend(["","## Installation","",
    f"The service bank has {len(geo['banks'][se['bank']]['available'])} available ducts. "
    "For each assignment, evaluate every occupied position against heat from all other loaded ducts. "
    "Use the connected current per set for losses. The hottest position sets the thermal limit. "
    "The primary diameter is jacket OD less twice the insulation wall. Check the equivalent solid diameter "
    "separately. A cooler isolated rating cannot be used for the shared bank.",
    "","| Circuit | Occupied ducts | Peak mutual rise | Thermal A/set by wall | Thermal A/set by area |",
    "|---|---|---:|---:|---:|"])
  for k,holes in ducts.items():
    o = selected[k]
    out.append(f"| {k} | {', '.join(holes)} | {rises[k]:.3f} K | {o['thermal']:.3f} | {o['alt_amp']:.3f} |")
  sizes = sorted({o['size'] for o in selected.values() if o['large']})
  tray = [o for o in selected.values() if o['width']]
  out.extend(["",
    f"Roof conductors share one tray. The heat balance uses {sum(o['sets']*o['ccc'] for o in tray)} loaded conductors "
    f"under direct sun. The installed width including grounds is {sum(o['width'] for o in tray):.3f} inches.",
    "",
    f"Stock above #{r['large_above']} AWG covers {len(sizes)} sizes ({', '.join(sizes)}). "
    "Choose copper or permitted aluminium against installed price, terminal capacity, tray occupancy, "
    "and the voltage budget of all downstream loads. Use equal XHHW-2 phase conductors in each set "
    "and one green copper THHN/THWN-2 ground per set. Count two wires on line-to-line branches, "
    "three on three-phase circuits. No line-to-neutral loads are scheduled. Confirm future neutral requirements. "
    "Scale grounds from Table 250.122 by the increase in phase area over the ampacity minimum at the chosen "
    "material and set count. For shared banks the baseline includes parallel sets of the same circuit only, "
    "which can result in a larger ground. Check retained terminals before any change.",
    "","## Installed cost","",
    f"Conductor net of {design['discount']*100:g}% quantity discount USD {cost['conductor_usd']:,.2f}, "
    f"terminations USD {cost['termination_usd']:,.2f}, interior rigid steel USD {cost['raceway_usd']:,.2f}. "
    f"Material USD {cost['material_usd']:,.2f} and labour USD {cost['labor_usd']:,.2f} "
    f"give USD {cost['total_usd']:,.2f} installed. Count both ends of each set, "
    "include end allowances in each raceway length and retain the existing banks and tray.",
    "","## Measurement record","",
    f"Add {p['termination_allowance_ft']} ft per end, then round up to a whole foot.",
    "","| Circuit | Plan | Horizontal ft | Riser ft | Total ft | Ampacity size before VD and stock |",
    "|---|---|---:|---:|---:|---|"])
  for key,row in selected.items():
    x,y = geo['segments'][key]
    out.append(f"| {key} | {geo['routes'][key]['sheet']} | {x:g} | {y:g} | {cs[key]['length']} | {row['base']} |")
  return ("\n".join(out)+"\n").encode()


def issue(root,target,brief,drawing_name,methods):
  import resource
  for key,limit in ((resource.RLIMIT_AS,1024<<20),(resource.RLIMIT_CPU,46)):
    soft,hard = resource.getrlimit(key)
    if soft==resource.RLIM_INFINITY or soft>limit:
      resource.setrlimit(key,(limit,hard))
  require(root==os.getcwd() and re.fullmatch(r"output/[\w.-]+\.zip",target) and not os.path.lexists(target),
          "inspect output and project root")
  geometry,basis_fn,duct,catalog,circuits,design = methods
  files = collect()
  require(fingerprint(files["task.md"])==brief,"brief changed")
  task = files["task.md"].decode()
  require(all(f in task for f in FIELDS+["calc_book.xlsx",drawing_name,"wire_schedule.csv",
          "constraint_register.xlsx","design_basis.md"]),"check delivery contract")
  tables,pdfs = sources(files)
  loads = tables["Connected loads"][1:]
  require(0<len(loads)<=100,"load count")
  count = int(re.search(r"connected load schedule, (\d+) rows",task)[1])
  require(count==len(loads),"missing circuit")
  geo = geometry(files,loads,0)
  basis = basis_fn(files,pdfs,geo["codes"])
  p = basis["params"]
  geo = geometry(files,loads,p["termination_allowance_ft"])
  require(basis["codes"]["nfpa70_edition"]==2023,"check grounding edition")
  project = one((m[1] for line in geo["code_lines"] if (m:=re.search(r"\bPROJECT ([A-Z]+-[0-9]+)\b",line))),
                "project stamp")
  book = catalog(files,pdfs,tables)
  cs = circuits(tables,geo,basis,book)
  solver = duct(pdfs,geo["banks"],dict(p,rules=basis["rules"]),dual=True)
  result = design(cs,basis,geo,book,solver)
  sel = result["selection"]
  assignments = [[k,i,tag] for k,o in sel.items() for i,tag in enumerate(o.get("ducts",[]),1)]
  peak = max(o["rise"] for o in sel.values() if "rise" in o)
  width = round(sum(o["width"] for o in sel.values()),6)
  sizes = sorted({o["size"] for o in sel.values() if o["large"]})
  prices,cost = ledger(sel,result["discount"])
  require(abs(cost["total_usd"]-result["cost"])<.04,"price recap")
  calc = dict(front_sheet=basis["front"]+[
      ["mutual_heating_rise_k",round(peak,8),"K","design_basis.md","Installation, worst occupied position"],
      ["tray_sum_od_in",width,"inch","wire_schedule.csv","Roof phase and grounding diameters"],
      ["distinct_large_sizes",len(sizes),"sizes","wire_schedule.csv",", ".join(sizes)],
      ["total_usd",cost["total_usd"],"USD","calc_book.xlsx","cost_ledger, Total"]],
      duct_assignment=assignments,cost_ledger=prices)
  data,rows = schedule(cs,sel)
  parts = {"wire_schedule.csv":data,drawing_name:drawing(rows,project,drawing_name.split("_")[0]),
           "calc_book.xlsx":workbook(calc,COLUMNS),
           "constraint_register.xlsx":workbook({"Requirements":basis["register"]},REG),
           "design_basis.md":narrative(cs,geo,basis,result,cost)}
  archive = bundle(parts)
  require(len(archive)<4<<20 and files==collect(),"inputs changed or oversized archive")
  publish(target,archive,None)
  worst = max(sel,key=lambda k:sel[k]["total_vd"])
  print(json.dumps(dict(saved=fingerprint(archive),bytes=len(archive),members=list(parts),
        project=project,circuits=len(rows),requirements=len(basis["register"]),prices=cost,
        sizes=sizes,sets_in_ducts=len(assignments),sum_od_inches=width,peak_rise_k=peak,
        total_drop_pct=[worst,sel[worst]["total_vd"]],candidates=result['candidates'],
        thermal_cuts=result['thermal_cuts'],regimes=result['regimes']),allow_nan=False))
