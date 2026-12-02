"""Build the bundled bilingual ocean field notes and their page previews."""
from functools import lru_cache
import math
from pathlib import Path
import shutil
import subprocess
import tempfile

import pymupdf as pdf

OUT = Path(__file__).resolve().parents[1] / 'static' / 'sample'
WIDTH, HEIGHT = 480, 605
MARGIN, RIGHT = 35, WIDTH - 35
INK, BLUE, MUTED, HAIR = '#182e48', '#285888', '#50677d', '#b2c6d6'
LIGHT_URL = 'https://oceanservice.noaa.gov/facts/light_travel.html'
GLOW_URL = 'https://oceanservice.noaa.gov/facts/biolum.html'


def rgb(value):
    return tuple(bytes.fromhex(value.lstrip('#'))[i] / 255 for i in range(3))


@lru_cache
def typeface(japanese, title=False):
    fallback = ('japan' if japanese else 'tiro' if title else 'helv')
    if japanese and shutil.which('kpsewhich'):
        file = 'HaranoAjiMincho-Regular.otf' if title else 'HaranoAjiGothic-Regular.otf'
        found = subprocess.run(['kpsewhich', file], capture_output=True, text=True)
        if found.returncode == 0:
            path = Path(found.stdout.strip())
            if shutil.which('pyftsubset'):
                with tempfile.TemporaryDirectory() as directory:
                    output = Path(directory) / 'subset.otf'
                    subprocess.run(['pyftsubset', str(path), f'--text-file={__file__}',
                                    f'--output-file={output}', '--no-hinting', '--retain-gids'], check=True)
                    data = output.read_bytes()
            else:
                data = path.read_bytes()
            return ('mincho' if title else 'gothic', data, pdf.Font(fontbuffer=data))
    return fallback, None, pdf.Font(fallback)


def line(page, a, b, color=HAIR, width=.5):
    page.draw_line(a, b, color=rgb(color), width=width)


def text(page, x, y, content, size=12, color=INK, title=False, right=False):
    font, data, metrics = typeface(any(ord(c) > 255 for c in content), title)
    if right:
        x -= metrics.text_length(content, fontsize=size)
    if data is not None:
        page.insert_font(fontname=font, fontbuffer=data)
    page.insert_text((x, y), content, fontsize=size, fontname=font, color=rgb(color))


def paragraph(page, y, content, ja, *, size=13, x=MARGIN, width=RIGHT-MARGIN, leading=19):
    _, _, font = typeface(ja)
    words = list(content) if ja else content.split()
    sep = '' if ja else ' '
    current = ''
    for word in words:
        added = sep.join((current, word)) if current else word
        if current and font.text_length(added, fontsize=size) > width and word not in '、。）」':
            text(page, x, y, current, size)
            current = word
            y += leading
        else:
            current = added
    if current:
        text(page, x, y, current, size)
    return y


def polygon(page, points, fill):
    shape = page.new_shape()
    shape.draw_polyline(points)
    shape.finish(color=None, fill=rgb(fill), closePath=True)
    shape.commit()


def rect(page, bounds, fill):
    page.draw_rect(bounds, color=None, fill=rgb(fill))


def frame(page, ja, number):
    # Three wave crests form the masthead of the field guide.
    for i in range(3):
        x, y = MARGIN, 25 + i * 2.8
        shape = page.new_shape()
        shape.draw_bezier((x, y), (x+3, y-3.2), (x+5, y+3.4), (x+8, y))
        shape.draw_bezier((x+8,y), (x+11,y-3.2), (x+13,y+3.4), (x+16,y))
        shape.finish(color=rgb(BLUE), width=.95, closePath=False)
        shape.commit()
    text(page, MARGIN+23, 32, '海洋フィールドノート' if ja else 'OCEAN FIELD NOTES', 9, BLUE)
    text(page, RIGHT, 32, '海洋生態学' if ja else 'Marine ecology', 9, MUTED, right=True)
    line(page, (MARGIN, 42), (RIGHT, 42))
    line(page, (MARGIN, HEIGHT-44), (RIGHT, HEIGHT-44))
    label = '資料：米国海洋大気庁（NOAA）' if ja else 'Source: NOAA National Ocean Service'
    text(page, MARGIN, HEIGHT-27, label, 8, MUTED)
    page.insert_link({'kind':pdf.LINK_URI,'from':pdf.Rect(MARGIN, HEIGHT-39, 233, HEIGHT-22),
                      'uri': LIGHT_URL if number == 1 else GLOW_URL})
    text(page, RIGHT, HEIGHT-27, f'{number} / 2', 8, MUTED, right=True)


def transect(page, top=152):
    x, w, h = MARGIN, RIGHT-MARGIN, 165
    def p(a, b):
        return x+w*a, top+h*b

    # Sky and water column. The bands represent light zones, not a linear depth scale.
    rect(page, (*p(0, 0), *p(1, 1)), '#deeff8')
    for start, end, color in ((.22,.44,'#b1dbed'),(.44,.69,'#69adce'),(.69,1,'#397baa')):
        rect(page, (*p(0,start),*p(1,end)),color)
    # Solidity of the light rays falls off through the sunlit and twilight layers.
    for a, delta in ((.56, .065),(.60,.035),(.68,.106),(.77,.048),(.81,.029)):
        polygon(page,[p(a,.22),p(a+delta,.22),p(a+delta-.085,.44),p(a-.065,.44)],'#c2e3ef')
        polygon(page,[p(a-.065,.44),p(a+delta-.085,.44),p(a-.12,.635)],'#79b7d2')

    # Cutaway from the sloping coast to a continental rise, with strata inside the section.
    floor=[(0,.07),(.048,.102),(.093,.085),(.122,.116),(.17,.139),(.21,.215),
           (.26,.249),(.315,.266),(.37,.298),(.407,.358),(.45,.471),(.49,.532),
           (.525,.662),(.57,.71),(.612,.747),(.645,.74),(.69,.8),(.735,.812),
           (.78,.844),(.805,.835),(.834,.863),(.889,.875),(.93,.85),(.966,.864),(1,.857)]
    polygon(page,[p(a,b) for a,b in floor]+[p(1,1),p(0,1)],'#295b87')
    for offset,color in ((.072,'#214f79'),(.196,'#1b456c'),(.347,'#153c60')):
        curve=[]
        for index,(a,b) in enumerate(floor):
            value=min(1,b+offset*(1-.23*a)+math.sin(index*.72)*.019)
            curve.append(p(a,value))
        polygon(page,curve+[p(1,1),p(0,1)],color)
    # Fine contours stay within the rock, while tick labels stay on the water side.
    for offset in (.035,.11,.151,.26,.405,.485,.572,.66,.735,.82):
        stroke=[p(a,min(1,b+offset+math.sin(a*12+offset*14)*.012)) for a,b in floor]
        visible=[i for i,point in enumerate(stroke) if point[1] < top+h-.1]
        if not visible:
            continue
        path=page.new_shape()
        path.draw_polyline(stroke[:min(len(stroke),visible[-1]+2)])
        path.finish(color=rgb('#5183a1'),width=.33,closePath=False)
        path.commit()
    # A small research vessel gives the sea surface an identifiable reference.
    cx, cy = p(.69,.22)
    polygon(page, [(cx-16,cy-3),(cx+15,cy-3),(cx+10,cy),(cx-11,cy)],'#20466c')
    rect(page,(cx-6,cy-7,cx+5,cy-3),'#f7fcff')
    rect(page,(cx-2,cy-10,cx+4,cy-7),'#507695')
    line(page,(cx+1,cy-16),(cx+1,cy-9),'#32526c',.7)
    line(page,(cx+1,cy-15),(cx+6,cy-7),'#507695',.5)
    line(page,p(.214,.22),p(1,.22),'#6ca5c4',.6)
    for at,label,color in ((.22,'0 m',BLUE),(.44,'200 m','#1a5377'),(.69,'1,000 m','#f2f8fb')):
        xpos,ypos=p(.98,at)
        text(page,xpos-5,ypos-3,label,8,color,right=True)
        line(page,(xpos-3,ypos),(xpos+1,ypos),color,.65)


def overview(page, ja):
    frame(page,ja,1)
    text(page,MARGIN,88,'深度で見る海の世界' if ja else 'The ocean in layers',33 if ja else 39,title=True)
    intro=('海面から深海へと潜るにつれ、太陽の光は少しずつ弱まり、やがて届かなくなる。'
           if ja else 'A descent from the sunlit surface into the deep reveals how quickly daylight disappears.')
    paragraph(page,112,intro,ja,size=13,leading=17)
    transect(page)
    text(page,MARGIN,335,'沿岸から外洋への模式断面図。深さの目盛りは等間隔ではない。'
         if ja else 'Schematic section from coast to open ocean. Depth intervals vary.',9,MUTED)
    line(page,(MARGIN,354),(RIGHT,354))
    text(page,MARGIN,385,'光はどこまで届くのか' if ja else 'How far does sunlight reach?',21 if ja else 24,title=True)
    body=('澄んだ海では、水深約200メートルまでは光合成に十分な光が届く。さらに深くなると光は急速に弱まり、水深約1,000メートルで太陽の光はほとんど消える。'
          if ja else 'In clear water, the upper 200 metres receive enough light for photosynthesis. Below that layer, daylight fades rapidly. By about 1,000 metres, almost none remains.')
    paragraph(page,411,body,ja)
    line(page,(MARGIN,484),(RIGHT,484))
    for xpos,value,en,jp in ((MARGIN,'200 m','Lower edge of the sunlit zone','有光層の下限'),(246,'1,000 m','Lower edge of the twilight zone','薄光層の下限')):
        text(page,xpos,520,value,26,BLUE,title=True)
        text(page,xpos,539,jp if ja else en,9,MUTED)


def habitats(page,ja):
    frame(page,ja,2)
    text(page,MARGIN,88,'光と生きものの関係' if ja else 'Life along the descent',32 if ja else 36,title=True)
    paragraph(page,114,('海の生きものが利用できる光の量は、水深によって変わる。' if ja else
              'Each layer offers marine life a different amount of light.'),ja,size=13)
    zones=[
        ('0–200 m','Sunlit waters','光が満ちる表層',
         'Phytoplankton use sunlight to make food. These tiny drifting organisms form the base of many marine food webs.',
         '植物プランクトンは太陽の光を利用して栄養をつくる。水中を漂うこれらの小さな生物は、多くの海の食物網を支えている。','#b1dbed'),
        ('200–1,000 m','The twilight zone','薄明かりの海',
         'Faint light still reaches these depths, but there is too little of it for photosynthesis. Light levels fall as the water deepens.',
         'ここまで届くわずかな光では、光合成はできない。深く潜るにつれ、水中の光はさらに弱くなる。','#69adce'),
        ('1,000 m +','The dark ocean','暗闇の深海',
         'In the absence of sunlight, many animals produce their own light. This chemical process is called bioluminescence.',
         '太陽の光が届かない深海では、自ら光をつくり出す動物が多い。この化学反応による発光を生物発光という。','#295b87')]
    for index,(depth,en,jp,eng,jpn,color) in enumerate(zones):
        y=154+index*125
        line(page,(MARGIN,y),(RIGHT,y))
        rect(page,(MARGIN,y+13,MARGIN+5,y+53),color)
        text(page,MARGIN+13,y+28,depth.replace('–','-'),13,BLUE)
        text(page,145,y+34,jp if ja else en,20,title=True)
        paragraph(page,y+57,jpn if ja else eng,ja,size=12,x=145,width=RIGHT-145,leading=16)
    text(page,MARGIN,546,'各層の境界は水の透明度などによって変わる。'
         if ja else 'Depths are approximate and depend on water clarity.',9,MUTED)


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    for ja, filename, prefix in ((False,'original.pdf','source'),(True,'translated.pdf','result')):
        with pdf.open() as doc:
            for draw in (overview, habitats):
                draw(doc.new_page(width=WIDTH,height=HEIGHT),ja)
            doc.set_metadata({'title':'深度で見る海の世界' if ja else 'The ocean in layers'})
            doc.save(OUT/filename,deflate=True,garbage=4)
        with pdf.open(OUT/filename) as doc:
            for idx,page in enumerate(doc, start=1):
                scale=1400/WIDTH
                page.get_pixmap(matrix=pdf.Matrix(scale,scale),alpha=False).save(OUT/f'{prefix}-{idx}.png')


if __name__ == '__main__':
    main()
