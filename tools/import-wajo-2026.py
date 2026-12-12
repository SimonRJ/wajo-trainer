#!/usr/bin/env python3
"""Import the verified 2026 UWA edition into a clean WAJO Trainer checkout."""
import argparse, hashlib, json, re, subprocess, tempfile, urllib.request
from pathlib import Path
import fitz

SOURCE = 'https://enrichedmaths.maths.uwa.edu.au/wajo/qnsandsolns/wajo26qnsoln.pdf'
ANSWERS = [84,15,7,373,11,30,30,856,30,54,36,80,26,144,336,72]
# Regions measured on the official 1024 x 1447 page screenshots; source page numbers are 1-based.
# Conversion uses each page's actual dimensions, not an assumed paper size.
Q = {'A': [(3,110,300,915,1325),(4,105,80,925,400)],
     'B': [(4,105,408,925,529)], 'C': [(4,105,536,925,650)],
     'D': [(4,105,663,925,765)], 'E': [(4,105,777,925,925)],
     'F': [(4,105,936,925,1010)], 'G': [(4,105,1021,925,1145)],
     'H': [(4,105,1155,925,1300)]}
S = {'A': [(14,105,210,925,1006)], 'B': [(14,105,1025,925,1170)],
     'C': [(14,105,1185,925,1258)], 'D': [(14,105,1275,925,1345),(15,105,80,925,365)],
     'E': [(15,105,385,925,930)], 'F': [(15,105,943,925,1155)],
     'G': [(15,105,1167,925,1340),(16,105,80,925,620)],
     'H': [(16,105,635,925,1345),(17,105,80,925,500)]}


def require(ok, message):
    if not ok: raise ValueError(message)


def sha(data): return hashlib.sha256(data).hexdigest()


def normalized(text): return ' '.join(text.lower().replace('’', "'").split())


def verify_source(doc):
    require(len(doc)==17 and not doc.needs_pass, 'Expected an unencrypted 17-page source')
    for p in doc:
        require(p.rotation==0 and p.rect.width<=612 and p.rect.height<=842 and abs(p.rect.width/p.rect.height-1024/1447)<.006, 'Unexpected page dimensions/rotation')
    for idx, words in [(0,['2026','individual questions','100 minutes']), (2,['2026','team question','50 minutes',"knight's tour"]), (4,['individual questions solutions']), (13,['team question solutions',"knight's tour"])]:
        t=normalized(doc[idx].get_text())
        require(all(w in t for w in words), f'Unexpected heading on source page {idx+1}: {words}')
    for idx in (0,1):
        require('solutions' not in normalized(doc[idx].get_text()), 'Solutions in individual question pages')
    # Official marks and answer key, independent of the repository's transcription.
    marks=[int(x) for x in re.findall(r'\[(\d+)\s+marks?\]', ' '.join(doc[i].get_text() for i in (0,1)), re.I)]
    require(marks==[1]*4+[2]*4+[3]*4+[4]*4, f'Unexpected official marks: {marks}')
    found=re.findall(r'\b(\d+)\.\s*Answer:\s*(\d+)\.', ' '.join(doc[i].get_text() for i in range(4,13)), re.I)
    require([(int(n),int(a)) for n,a in found]==list(enumerate(ANSWERS,1)), 'Unexpected official answer key')
    for label in 'ABCDEFGH':
        require(re.search(r'(?m)^\s*'+label+r'\.', doc[3].get_text()), f'Missing question {label}')


def region(doc, box, offset):
    p,x0,y0,x1,y1=box; rect=doc[p-1].rect
    return [p-offset, *[round(v,2) for v in (x0*rect.width/1024,y0*rect.height/1447,x1*rect.width/1024,y1*rect.height/1447)]]


def crop_text(doc, box):
    p,*coords=region(doc,box,0)
    return doc[p-1].get_text(clip=fitz.Rect(coords))


def mappings(doc):
    items=[]; solutions={}
    for label in 'ABCDEFGH':
        key=f'wajo26_team_q{label}'
        for box in Q[label]+S[label]:
            require(crop_text(doc,box).strip(), f'Empty crop {label}: {box}')
        require(re.search(r'\b'+label+r'\.', crop_text(doc,Q[label][-1])), f'Missing question label {label} in crop')
        require(re.search(r'\b'+label+r'\.', crop_text(doc,S[label][0])), f'Missing solution label {label} in crop')
        items.append(dict(id=key,number=label,marks=None,answerFormat='written',workingRequired=True,pages=[region(doc,b,0) for b in Q[label]]))
        solutions[key]=dict(answer=None,pages=[region(doc,b,4) for b in S[label]])
    team=dict(id='wajo-2026-team',year=2026,title='WAJO 2026 Team',entries=8,questions=8,marks=None,minutes=50,team=True,
              referencePages=[region(doc,(3,105,65,925,1330),0),region(doc,(4,105,75,925,1325),0)],solutionPage=10,content=items)
    return team,solutions


def split(doc, first, last, bookmarks):
    with fitz.open() as out:
        out.insert_pdf(doc,from_page=first,to_page=last,links=False,annots=False,widgets=False)
        out.set_toc(bookmarks)
        out.set_metadata({'title':'WAJO 2026 – '+('Questions' if first==0 else 'Worked solutions'),'author':'Western Australian Junior Mathematics Olympiad','subject':SOURCE})
        data=out.tobytes(garbage=4,deflate=True,no_new_id=True)
    with fitz.open(stream=data,filetype='pdf') as check:
        require(len(check)==last-first+1 and check.get_toc()==bookmarks,'Invalid split PDF')
        for i,p in enumerate(check):
            original=doc[first+i]
            require(p.rect==original.rect,'Page dimensions changed')
            # Original typography and diagrams must remain pixel-identical at 144 dpi.
            a=original.get_pixmap(matrix=fitz.Matrix(2,2),annots=False)
            b=p.get_pixmap(matrix=fitz.Matrix(2,2),annots=False)
            require(a.samples==b.samples,f'Render mismatch on source page {first+i+1}')
            require(p.get_text()==original.get_text(),f'Text mismatch on source page {first+i+1}')
    return data


def git(root,*args): return subprocess.check_output(['git','-C',str(root),*args])


def build(root, data):
    changes={}
    def read(p): return (root/p).read_bytes()
    def obj(p): return json.loads(read(p))
    def put(p,v): changes[p]=(json.dumps(v,ensure_ascii=False,indent=2)+'\n').encode()
    def edit(p, pairs):
        text=read(p).decode()
        for a,b in pairs:
            require(text.count(a)==1, f'Expected exactly one edit anchor in {p}: {a[:100]}')
            text=text.replace(a,b,1)
        changes[p]=text.encode()
    with fitz.open(stream=data,filetype='pdf') as doc:
        verify_source(doc)
        team,keys=mappings(doc)
        for kind,first,last,bm in [('questions',0,3,[[1,'Individual questions',1],[1,'Team question – Knight’s Tour',3]]),('solutions',4,16,[[1,'Individual solutions',1],[1,'Team solutions – Knight’s Tour',10]])]:
            changes[f'papers/wajo-2026-{kind}.pdf']=split(doc,first,last,bm)
    p='data/wajo/team-papers.json'; old=obj(p)
    require([x['year'] for x in old['papers']]==list(range(2025,1999,-1)),'Unexpected team catalogue')
    old['papers'].insert(0,team);put(p,old)
    p='data/wajo/team-solutions.json'; old=obj(p)
    require('wajo-2026-team' not in old,'2026 team keys already present')
    put(p,{'wajo-2026-team':keys,**old})
    p='data/wajo/2026-questions.json'; old=obj(p)
    require([q['id'] for q in old]==[f'wajo26_q{i}' for i in range(1,17)],'Unexpected individual IDs')
    require([q['marks'] for q in old]==[1]*4+[2]*3+[3]*5+[4]*4,'Unexpected individual marks')
    old[7]['marks']=2;put(p,old)
    existing=obj('data/wajo/2026-solutions.json')
    require([existing[q['id']]['answer'] for q in old]==ANSWERS,'Individual keys differ from source')
    p='data/wajo/papers.json';old=obj(p)
    require(old['papers'][0]['id']=='wajo-2026' and old['papers'][0]['marks']==41,'Unexpected individual catalogue')
    old['papers'][0]['marks']=40;put(p,old)
    p='papers/SHA256SUMS'; manifest=read(p).decode().splitlines()
    require(len(manifest)==54,'Expected 54 manifest entries')
    expected_paths=sorted(f'papers/wajo-{year}-{kind}.pdf' for year in range(2000,2027) for kind in ('questions','solutions'))
    seen=[]; updated=[]
    for line in manifest:
        m=re.fullmatch(r'([0-9a-f]{64})  (papers/wajo-20\d{2}-(?:questions|solutions)\.pdf)',line)
        require(m,'Malformed manifest'); digest,path=m.groups();seen.append(path)
        require(sha(read(path))==digest,f'Existing PDF integrity failed: {path}')
        updated.append(f'{sha(changes[path]) if path in changes else digest}  {path}')
    require(seen==expected_paths,'Manifest coverage/order mismatch')
    changes[p]=('\n'.join(updated)+'\n').encode()
    edit('app.js', [('2006: "Reconstructed questions · official solutions",\n    2026: "Reconstructed individual round · team paper pending"','2006: "Reconstructed questions · official solutions"'),
        ("(y === 2026 ? '?v=2025-layout' : '')", "(y === 2026 ? '?v=official-2026' : '')"),
        ("path + 'solutions.pdf\" target=", "path + 'solutions.pdf' + (y === 2026 ? '?v=official-2026' : '') + '\" target="),
        ('y <= 2025 ?', 'y <= 2026 ?'),
        ('The 2026 individual round was reconstructed from the ProblemSolvingEducation practice compilation.', 'The 2026 archive uses the official UWA competition pages for both rounds.'),
        ("./exam.mjs?v=security", "./exam.mjs?v=official-2026")])
    edit('exam.mjs', [('Team papers · 2000–2025','Team papers · 2000–2026'),
        ('        ${teamsOnly ? \'<p class="sub">The 2026 team paper is awaiting a verified copy.</p>\' : \'\'}\n',''),
        ('?v=training`).then(response =>','?v=official-2026`).then(response =>')])
    # Archive URL validation remains intact; only the two known 2026 PDFs get a new cache key.
    edit('exam-pdf.mjs', [('getDocument({ url: file, isEvalSupported: false, enableXfa: false })', "getDocument({ url: file.includes('wajo-2026-') ? `${file}?v=official-2026` : file, isEvalSupported: false, enableXfa: false })")])
    # Ensure module cache busting for the PDF renderer too.
    s=changes['exam.mjs'].decode(); require(s.count("'./exam-pdf.mjs'")==1 or s.count("'./exam-pdf.mjs?v=security'")==1 or re.search(r"'\./exam-pdf\.mjs\?v=[^']+'",s), 'PDF module import not found')
    changes['exam.mjs']=re.sub(r"'\./exam-pdf\.mjs(?:\?v=[^']+)?'", "'./exam-pdf.mjs?v=official-2026'",s).encode()
    edit('index.html',[('app.js?v=security','app.js?v=official-2026')])
    edit('README.md', [('The 2000–2025 editions include both the individual and team rounds','All 27 editions include both the individual and team rounds'),
        ('reproduce the 16 individual questions from the practice compilation. The question paper follows the 2025 WAJO booklet layout. The 2026 team round is pending a verified copy.',f'preserve the original competition pages from [UWA’s official 2026 edition]({SOURCE}), including the 50-minute Knight’s Tour team investigation.'),
        ('all 26 available rounds from 2000 to 2025','all 27 rounds from 2000 to 2026'),
        ('2000–2025 team sitting displays','2000–2026 team sitting displays'),
        ('including the 2026 compilation’s total of 41','with the 2026 mark total corrected to the official 40 (Question 8 is worth 2)'),
        ('The original pages were recovered from archived copies of UWA’s WAJO collection.','The original pages were recovered from archived copies of UWA’s WAJO collection; the 2026 edition is sourced directly from UWA. The original PDF pages are retained without re-typesetting. Existing 2026 individual transcriptions and corrected explanatory notes are retained.')])
    edit('tools/check-exams.mjs', [('Array.from({ length: 26 }, (_, index) => 2025 - index)','Array.from({ length: 27 }, (_, index) => 2026 - index)'),
        ('assert.equal(papers[0].marks, 41);', '''assert.equal(papers[0].marks, 40);
assert.equal(byYear.get(2026).questions[7].marks, 2);
assert.deepEqual(Object.values(byYear.get(2026).solutions).map(key => key.answer), '''+json.dumps(ANSWERS)+''');
const officialTeam = teamPapers[0];
assert.equal(officialTeam.id, 'wajo-2026-team');
assert.equal(officialTeam.minutes, 50);
assert.equal(officialTeam.marks, null);
assert.equal(officialTeam.solutionPage, 10);
assert.deepEqual(officialTeam.content.map(q => q.number), [...'ABCDEFGH']);
assert(officialTeam.content.every(q => q.workingRequired && q.marks === null && q.pages.every(p => p[0] === 3 || p[0] === 4)));
assert.deepEqual(officialTeam.referencePages.map(p => p[0]), [3, 4]);
const officialKeys = teamSolutions[officialTeam.id];
assert(Object.values(officialKeys).every(key => key.answer === null && key.pages.every(p => p[0] >= 10 && p[0] <= 13)));
assert.deepEqual(Object.values(officialKeys).map(key => key.pages.map(p => p[0])), [[10],[10],[10],[10,11],[11],[11],[11,12],[12,13]]);
assert.equal(gradePaper(byYear.get(2026).questions, Object.fromEntries(Object.entries(byYear.get(2026).solutions).map(([id,key]) => [id,{answer:String(key.answer)}])), byYear.get(2026).solutions).score, 40);''')])
    return changes


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--repo',type=Path,default=Path.cwd());ap.add_argument('--source',type=Path,help='Local original PDF, otherwise download from UWA');ap.add_argument('--patch',type=Path,required=True,help='Output binary git patch outside the checkout');args=ap.parse_args()
    root=args.repo.resolve(); patch=args.patch.resolve()
    require(root not in patch.parents,'Patch output must be outside checkout')
    require(not patch.exists(),'Patch output already exists')
    require(not git(root,'status','--porcelain'),'Use a clean Git checkout (keep this importer outside the repo)')
    if args.source: data=args.source.read_bytes()
    else:
        with urllib.request.urlopen(SOURCE,timeout=45) as response:
            require(response.geturl()==SOURCE,'Unexpected source redirect');data=response.read(15_000_001)
    require(data.startswith(b'%PDF-') and len(data)<=15_000_000,'Invalid or oversized source')
    changes=build(root,data)
    original={p:(root/p).read_bytes() for p in changes}
    try:
        for p,content in changes.items(): (root/p).write_bytes(content)
        for p in ['app.js','exam.mjs','exam-pdf.mjs','tools/check-exams.mjs']:
            subprocess.run(['node','--check',p],cwd=root,check=True)
        subprocess.run(['node','tools/check-exams.mjs'],cwd=root,check=True)
        diff=git(root,'diff','--binary','--',*changes)
        require(diff,'Empty patch')
        patch.write_bytes(diff)
    except BaseException:
        for p,content in original.items(): (root/p).write_bytes(content)
        raise
    print('Official source SHA-256:',sha(data))
    for p in ('papers/wajo-2026-questions.pdf','papers/wajo-2026-solutions.pdf'):
        print(sha(changes[p]),p)
    print('Verified original-page render/text parity; archive regression passed. Patch:',patch)

if __name__=='__main__': main()
