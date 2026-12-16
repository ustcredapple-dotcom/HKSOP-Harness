"""Register matched supplier assemblies, optic subsolids and four-bolt feet to a native project."""
import argparse,hashlib,json,math,os,shutil,subprocess
from pathlib import Path
from hksop_runtime import library_root,resolve_node

def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def read(f):return json.loads(f.read_bytes())
def asset_root(root):
    configured = os.environ.get("HKSOP_FOCUS_ASSETS")
    base = Path(configured).expanduser() if configured else root / "optical-assets/pm532"
    if not (base / "head-registration.json").is_file() or not (base / "kit-datums.json").is_file():
        raise ValueError("请设置 HKSOP_FOCUS_ASSETS，指向已获授权的调焦头几何与登记目录。")
    return base.resolve()
def select_head(records, key, rays):
    """A registration covers a measured interval, not every wavelength of a catalog lens."""
    choices = []
    for entry in records.get("bands", [records]):
        lo, hi = entry.get("wavelengthRangeNm", [531.99, 532.01])
        if not (0 < lo <= hi and math.isfinite(hi)):
            raise ValueError("非法调焦波段 " + key)
        if lo < 531.99 or hi > 532.01:
            if not all(isinstance(entry.get(k), str) and entry[k].strip()
                       for k in ("lensModel", "calibrationEvidence")):
                raise ValueError("非 532 nm 调焦头需透镜型号、实模及定焦依据 " + key)
        if rays and all(lo <= r["wavelengthNm"] <= hi for r in rays):
            choices.append(entry)
    if len(choices) != 1:
        raise ValueError(key + " 需唯一适用当前波段的透镜与裸纤法兰实模登记")
    selected = choices[0]
    for field in ("bflMm", "lensFrontYmm"):
        v = selected["focus"][field]
        if not math.isfinite(v) or v <= 0:
            raise ValueError("非法调焦基准 " + key)
    return selected


def focus_extension(node, reg, ray, index):
    # MFT uses a fixed 9.55 mm reference plane. Preserve both astigmatic axes.
    k = node["id"]
    emit = ray["source"] == k and ray.get("hit") != k
    a = math.radians(node["rotationDeg"])
    unit = (-math.sin(a), math.cos(a), 0)
    p0 = list(ray["a"] if emit else ray["b"])
    length = reg["focus"]["lensFrontYmm"] - 9.55
    if not math.isfinite(length) or length <= 0:
        raise ValueError("调焦头光程无效 " + k)
    p1 = [v+length*u for v, u in zip(p0, unit)]
    start, end = (p1, p0) if emit else (p0, p1)
    advance = -length if emit else ray["rangeMm"]
    def propagate(q):
        return [q[0]+advance, q[1]]
    return dict(id="lens-" + k + (f"-{index}" if index else ""), a=start, b=end,
                q=propagate(ray["q"]), qSagittal=propagate(ray.get("qSagittal", ray["q"])),
                wavelengthNm=ray["wavelengthNm"], index=ray.get("index", 1), m2=ray.get("m2", 1),
                source=k, hit=k, interactionIds=[k], rangeMm=length)


def focus_rays(key, segments):
    # Native sourceId persists across split paths. Limit the extension to adjacent segments.
    return [r for r in segments if key in r.get("interactionIds", [r.get("hit"), r.get("source")])
            and key in (r.get("hit"), r.get("source"))]


def prepare(project,root,out,segments,ledger=None,copy_assets=False):
    data=read(project);base=asset_root(root);out.mkdir(parents=True,exist_ok=True)
    if copy_assets:
        for f in base.rglob('*'):
            if f.is_file() and not f.name.startswith('._'):
                dest=out/f.relative_to(base);dest.parent.mkdir(parents=True,exist_ok=True)
                if not dest.exists() or sha(dest)!=sha(f):shutil.copy2(f,dest)
        base=out
    def name(f):return os.path.relpath(f,out) if copy_assets else str(f)
    records=read(base/'head-registration.json');rules=read(base/'kit-datums.json')
    insts={};spatial=[];heads={};supp=[]
    for n in data["layout"]["instances"]:
        k=n['id'];kit=n.get('kitId')
        if kit in rules:
            entry=dict(rules[kit]);entry['step']=str(root/'library/assets'/entry['step']);insts[k]=entry
        if kit!='fiber-coupling-mft-rear-r3':continue
        rays = focus_rays(k, segments)
        reg = select_head(records, k, rays)
        entry = dict(reg, step=name(base / reg["step"]))
        insts[k] = entry
        heads[k] = reg["focus"]
        spatial.extend(focus_extension(n, reg, r, i) for i, r in enumerate(rays))
    screw=base/'M6x12-ISO4762.step'
    if ledger:
        holes=read(ledger)
        for k,row in holes['nodes'].items():
            if row.get("mode")!="direct":continue
            for f in row['screws']:
                supp.append(dict(id='M6x12-'+f['id'],carrier=k,step=name(screw),sha256=sha(screw),centerMm=[f['xMm'],f['yMm'],6.0],seatHeightMm=6))
    dst=out/'geometry.json';dst.write_text(json.dumps(dict(projectSha256=sha(project),instances=insts,spatialSegments=spatial,supportFasteners=supp,focusModels=heads),ensure_ascii=False,indent=2))
    return dst
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('project',type=Path);p.add_argument('-o',type=Path,required=True);p.add_argument('--ledger',type=Path);p.add_argument('--copy-assets',action='store_true');p.add_argument('--root',type=Path);a=p.parse_args()
    rt=library_root(a.root);run=subprocess.run([resolve_node(rt),str(Path(__file__).with_name('native_segments.cjs')),str(rt),str(a.project.resolve())],check=True,capture_output=True,text=True)
    print(prepare(a.project,rt,a.o,json.loads(run.stdout)['segments'],a.ledger,a.copy_assets))
