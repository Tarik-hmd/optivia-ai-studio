"""ASS captions, using actual word timing when available."""
import re

def words_for(c):
    words = c.get('words') or []
    if ' '.join(w['text'].strip() for w in words).split() == c['text'].split() and words:
        return words
    tokens = c['text'].split()
    step = (c['end']-c['start']) / max(1,len(tokens))
    return [dict(text=w,start=c['start']+i*step,end=c['start']+(i+1)*step) for i,w in enumerate(tokens)]

def stamp(t):
    n=max(0,round(t*100)); return f'{n//360000}:{n//6000%60:02}:{n//100%60:02}.{n%100:02}'

def safe(s):
    return re.sub(r'[\r\n]+',' ',s).replace('\\','／').replace('{','｛').replace('}','｝')

def ass_color(s):
    return '&H00'+s[5:7]+s[3:5]+s[1:3]

def generate_ass(captions,path,edit):
    align={'top':8,'middle':5,'bottom':2}[edit.position]
    color=ass_color(edit.color); accent=ass_color(edit.accent)
    header=f'''[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,{edit.size*3.1},{color},{accent},&H00000000,&H00000000,{-1 if edit.bold else 0},0,0,0,100,100,0,0,1,5,1,{align},60,60,230,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
'''
    lines=[]
    def event(a,b,text):
        a=max(a,edit.start); b=min(b,edit.end)
        if b>a and stamp(a-edit.start)!=stamp(b-edit.start):
            lines.append(f'Dialogue: 0,{stamp(a-edit.start)},{stamp(b-edit.start)},Default,,0,0,0,,{text}')
    for c in captions:
        if edit.animation=='none':
            event(c['start'],c['end'],safe(c['text'])); continue
        words=words_for(c)
        for offset in range(0,len(words),4):
            group=words[offset:offset+4]
            for i,w in enumerate(group):
                a=w['start']; b=group[i+1]['start'] if i+1<len(group) else w['end']
                parts=[]
                for j,v in enumerate(group):
                    tag=r'{\c'+(accent if i==j else color)+'&}'
                    if i==j and edit.animation!='karaoke':
                        tag=tag[:-1]+(r'\fscx125\fscy125\t(0,150,\fscx100\fscy100)' if edit.animation=='pop' else r'\fscx80\fscy80\t(0,90,\fscx120\fscy120)\t(90,220,\fscx100\fscy100)')+'}'
                    parts.append(tag+safe(v['text'].strip())+r'{\r}')
                event(a,b,' '.join(parts))
    with open(path,'w',encoding='utf-8-sig') as f: f.write(header+'\n'.join(lines)+'\n')
