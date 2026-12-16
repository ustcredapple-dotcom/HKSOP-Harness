#!/usr/bin/env python3
"""Build the offline showcase; optional outlined covers need fontTools and a CJK font."""
import argparse
import base64
import hashlib
import html
import json
from pathlib import Path
import re
import sys
import struct
import zlib

ROOT=Path(__file__).resolve().parents[1]
LOGO=Path('plugins/hksop-step3-manufacture/skills/export-packages/references/logo/hksop-logo-mono.svg')
NAMES=('hksop-step1-optics','hksop-step2-board','hksop-custom-part','hksop-step3-manufacture')
SCHEMATIC=Path('examples/pm-fiber-1x3-532/schematic.svg')
SCHEMATIC_COVER=Path('docs/assets/schematic-cover.png')
ASSEMBLY=Path('examples/pm-fiber-1x3-532/assembly-preview.png')

def data(path,mime):
    return 'data:'+mime+';base64,'+base64.b64encode((ROOT/path).read_bytes()).decode()

def optimize_png(raw, level=9):
    """Losslessly recompress scanlines; preserve every non-image PNG chunk."""
    if raw[:8]!=b'\x89PNG\r\n\x1a\n':raise ValueError('Invalid PNG header')
    chunks=[];offset=8
    while offset<len(raw):
        size=struct.unpack('>I',raw[offset:offset+4])[0]
        kind=raw[offset+4:offset+8];payload=raw[offset+8:offset+8+size]
        crc=struct.unpack('>I',raw[offset+8+size:offset+12+size])[0]
        if zlib.crc32(kind+payload)!=crc:raise ValueError('Invalid PNG CRC')
        chunks.append((kind,payload));offset+=size+12
    scanlines=zlib.decompress(b''.join(p for k,p in chunks if k==b'IDAT'))
    compressed=zlib.compress(scanlines,level)
    if zlib.decompress(compressed)!=scanlines:raise ValueError('PNG image data changed')
    output=[raw[:8]];written=False
    for kind,payload in chunks:
        if kind==b'IDAT':
            if written:continue
            payload=compressed;written=True
        output.append(struct.pack('>I',len(payload))+kind+payload+struct.pack('>I',zlib.crc32(kind+payload)))
    return b''.join(output)

def page():
    content=(ROOT/'docs/showcase.template.html').read_text()
    version=json.loads((ROOT/'packaging/release.json').read_bytes())['version']
    translations=json.loads((ROOT/'docs/showcase.i18n.json').read_bytes())
    if set(translations['zh'])!=set(translations['en']):raise ValueError('Incomplete translation keys')
    catalog=json.loads((ROOT/'compatibility.json').read_bytes())['core']['validatedCatalog']
    for language in translations.values():
        language['compatNote']=language['compatNote'].format(version=version)
    outputs=('schematic.svg / trace.json','.zzoptics.json / custom-wishes.json','cad-tasks.json / STEP / 2D','assembly.step / 2 ZIPs')
    cards=[]
    for i,name in enumerate(NAMES):
        cards.append(f'''<details class="stage{' custom' if i==2 else ''}"><summary><div class="stage-head"><img src="{data(Path('plugins')/name/'assets/logo.svg','image/svg+xml')}" width="128" height="128" data-i18n-alt="stage{i}_alt"><span class="step mono" data-i18n="stage{i}_badge"></span></div><h3 data-i18n="stage{i}_title"></h3><span class="package mono">{name}</span><p data-i18n="stage{i}_description"></p><div class="outputs mono">{outputs[i]}</div><div class="gate" data-i18n="stage{i}_gate"></div></summary><div class="detail" data-i18n="stage{i}_detail"></div></details>''')
    tokens={'VERSION':version,'CATALOG':html.escape(catalog),'STAGES':'\n'.join(cards),'I18N':json.dumps(translations,ensure_ascii=False,separators=(',',':')),'LOGO':data(LOGO,'image/svg+xml'),'SCHEMATIC':data(SCHEMATIC,'image/svg+xml'),'ASSEMBLY':data(ASSEMBLY,'image/png')}
    for weight in (400,800):tokens['FONT'+str(weight)]=data(Path(f'docs/assets/manrope-{weight}.woff'),'font/woff')
    for key,value in tokens.items():content=content.replace('@@'+key+'@@',value)
    if re.search(r'@@[A-Z0-9]+@@',content):raise ValueError('Unresolved template token')
    # Each asset is embedded once. The standalone page makes no resource requests.
    return content


def covers(cjk_font, cjk_index, schematic_font):
    import resvg_py
    from fontTools.ttLib import TTFont
    from fontTools.pens.svgPathPen import SVGPathPen
    fonts={w:TTFont(ROOT/f'docs/assets/manrope-{w}.woff') for w in (400,800)}
    cjk=TTFont(cjk_font,fontNumber=cjk_index)
    schematic_face=TTFont(schematic_font,fontNumber=0)['name'].getDebugName(1)
    # Rasterize the original SVG before nesting: resvg does not propagate fonts
    # into an SVG image, which would silently omit the inset's text labels.
    (ROOT/SCHEMATIC_COVER).write_bytes(optimize_png(resvg_py.svg_to_bytes(
        svg_path=str(ROOT/SCHEMATIC),width=1640,
        font_files=[str(schematic_font)],font_family=schematic_face,
        sans_serif_family=schematic_face)))
    inputs=[LOGO,SCHEMATIC,SCHEMATIC_COVER,ASSEMBLY,Path('docs/showcase.i18n.json'),Path('examples/quickstart/399.json'),Path('packaging/release.json')]+[Path(f'docs/assets/manrope-{w}.woff') for w in (400,800)]
    version=json.loads((ROOT/'packaging/release.json').read_bytes())['version']
    rows={}
    for lang in ('zh','en'):
        bits=['<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="1280" height="640" viewBox="0 0 1280 640" role="img" aria-labelledby="cover-title cover-desc">',
        '<title id="cover-title">HKSOP Harness — '+('离线光路设计' if lang=='zh' else 'Offline optical design')+'</title>',
        '<desc id="cover-desc">Run python3 harness.py studio for a 399 nm five-output reference design. Separate PM-532 1×3 R2 CAD example with 2.727 mm clearance lower bound. Physical power and PER remain to be measured.</desc>',
        '<defs><pattern id="grid" width="25" height="25" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r=".85" fill="#152C36" opacity=".07"/></pattern><clipPath id="canvas"><rect x="1" y="1" width="1278" height="638" rx="24"/></clipPath><clipPath id="assembly"><rect x="671" y="76" width="555" height="391" rx="7"/></clipPath></defs>',
        '<rect x="1" y="1" width="1278" height="638" rx="24" fill="#FCFBF7" stroke="#CBD5E1"/>',
        '<rect width="1280" height="640" fill="url(#grid)" clip-path="url(#canvas)"/>',
        f'<image x="56" y="51" width="260" height="61.5543" preserveAspectRatio="xMidYMid meet" xlink:href="{data(LOGO,"image/svg+xml")}"/>']
        def rect(x,y,w,h,fill,stroke=None,rx=4):bits.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}"'+(f' stroke="{stroke}"' if stroke else '')+'/>')
        def text(value,x,y,size,weight=400,color='#152C36',spacing=0):
            # Outlines make PNG/SVG exports independent of the viewer's installed fonts.
            start=x;paths=[]
            for char in value:
                font=fonts[weight] if ord(char) in fonts[weight].getBestCmap() else cjk
                cmap=font.getBestCmap();glyph_name=cmap.get(ord(char))
                if glyph_name is None:raise ValueError('Missing cover glyph: '+char)
                glyph=font.getGlyphSet()[glyph_name];scale=size/font['head'].unitsPerEm
                pen=SVGPathPen(font.getGlyphSet());glyph.draw(pen);path=pen.getCommands()
                if path:paths.append(f'<path transform="translate({x:.4f} {y}) scale({scale:.6f} {-scale:.6f})" d="{path}"/>')
                x+=glyph.width*scale+spacing
            bits.append('<g fill="'+color+'" aria-label="'+html.escape(value,quote=True)+'">'+''.join(paths)+'</g>')
            return x-start
        text('HARNESS  /  v'+version,57,143,12,800,'#47636D',1)
        if lang=='zh':
            for n,line in enumerate(['从功率和频移目标','设计五路光路']):text(line,54,232+n*58,46,800)
            text('在本机复现 399 nm 示例，查看三路双程和两路单程 AOM。',57,341,16,400,'#47636D')
            text('一个仓库即可离线追迹、排板和复算。',57,368,16,400,'#47636D')
            labels=['01 光路追迹','02 参考排板','定制支线','03 实模核验']
        else:
            for n,line in enumerate(['Design five beam paths','from power and','frequency targets.']):text(line,54,208+n*47,41,800)
            text('Try three double-pass and two single-pass AOM branches at 399 nm.',57,347,15,400,'#47636D')
            text('Trace, lay out and replay the design offline from one repository.',57,372,15,400,'#47636D')
            labels=['01 Optics','02 Layout','Custom CAD','03 3D checks']
        rect(56,398,357,45,'#152C36',None,5)
        text('>',71,426,19,800,'#66DB92')
        text('python3 harness.py studio',95,426,18,800,'#FCFBF7',.6)
        bits.append('<path d="M80 494H595" stroke="#168148" stroke-width="1.5"/>')
        for i,(x,w,label) in enumerate(zip([56,188,320,452],[118,118,118,148],labels)):
            rect(x,478,w,32,'#ECE4F6' if i==2 else '#F5F8F7','#c8d9d0')
            text(label,x+11,499,11,800,'#6D4C9E' if i==2 else '#152C36')
        text('参考设计仅供审阅。加工前须核定选型、实模和验收记录。' if lang=='zh' else 'For design review only. Manufacturing requires verified parts, CAD and checks.',57,540,12,400,'#47636D')
        text('v'+version+'    /    Python 3.11+    /    All Rights Reserved',57,586,11,400,'#47636D')
        rect(671,76,555,391,'#F5F8F7','#bbcfc7',7)
        bits.append(f'<image x="675" y="83" width="547" height="368" preserveAspectRatio="xMidYMid meet" clip-path="url(#assembly)" xlink:href="{data(ASSEMBLY,"image/png")}"/>')
        # Technical inset has its own border; the official logo never gets a box or shadow.
        rect(648,408,344,145,'#152c36',None,6);bits[-1]=bits[-1].replace('/>',' opacity=".08"/>')
        rect(643,402,344,145,'#FCFBF7','#168148',5)
        text('01 / '+('逻辑原理图' if lang=='zh' else 'LOGICAL SCHEMATIC'),656,422,9,800,'#168148',.5)
        bits.append(f'<image x="651" y="431" width="328" height="109" preserveAspectRatio="xMidYMid meet" xlink:href="{data(SCHEMATIC_COVER,"image/png")}"/>')
        bits.append('<path d="M994 523H1179V476" stroke="#168148" stroke-width="1.5" fill="none"/><circle cx="1179" cy="476" r="4" fill="#22C55E"/>')
        text('PM-532 · 1×3 R2 · 450×300 mm',670,582,12,800,'#152C36')
        text('2.727 mm '+('三维净空下界 · 数字总装核验' if lang=='zh' else '3D clearance lower bound · CAD verified'),670,605,10,400,'#47636D')
        bits.append('</svg>')
        dest=ROOT/f'docs/assets/cover-{lang}.svg';dest.write_text('\n'.join(bits)+'\n')
        rows[dest.name]=hashlib.sha256(dest.read_bytes()).hexdigest()
    png_rows={}
    for lang in ('zh','en'):
        dest=ROOT/f'docs/assets/cover-{lang}.png'
        dest.write_bytes(optimize_png(resvg_py.svg_to_bytes(svg_path=str(dest.with_suffix('.svg')),width=2560,height=1280),level=7 if lang=="zh" else 9))
        png_rows[dest.name]=hashlib.sha256(dest.read_bytes()).hexdigest()
    manifest={'format':'hksop-showcase-assets-v1','version':version,'canvas':[1280,640],'pngCanvas':[2560,1280],'originalLogoUnmodified':True,'cjkOutlines':cjk['name'].getDebugName(1)+' '+cjk['name'].getDebugName(2)+'; document glyph outlines only, no font file distributed.','inputs':{str(p):hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in inputs},'svg':rows,'png':png_rows,'renderer':'resvg-py 0.5.0; 2560x1280; lossless zlib PNG optimization; schematic rasterized separately with '+schematic_face,'schematicDerivative':{'source':str(SCHEMATIC),'output':str(SCHEMATIC_COVER),'width':1640,'fontFamily':schematic_face,'fontSha256':hashlib.sha256(Path(schematic_font).read_bytes()).hexdigest()}}
    (ROOT/'docs/assets/cover-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--check',action='store_true');p.add_argument('--covers',action='store_true');p.add_argument('--cjk-font',type=Path);p.add_argument('--cjk-index',type=int,default=0);p.add_argument('--schematic-font',type=Path);a=p.parse_args()
    result=page();dest=ROOT/'docs/index.html'
    if a.check:
        if not dest.exists() or dest.read_text()!=result:p.exit(1,'Showcase is stale. Run scripts/build_showcase.py\n')
        print('PASS self-contained showcase matches its sources')
    else:dest.write_text(result);print(dest.relative_to(ROOT),len(result.encode()),'bytes')
    if a.covers:
        if not a.cjk_font or not a.schematic_font:p.error('--covers requires --cjk-font and --schematic-font')
        covers(a.cjk_font,a.cjk_index,a.schematic_font)

if __name__=='__main__':main()
