"""Offline synthetic-fixture tests (not the official PDF or full repository)."""
import importlib.util, json, tempfile, unittest, subprocess, hashlib
from pathlib import Path
import fitz
spec=importlib.util.spec_from_file_location('importer', Path(__file__).with_name('import-wajo-2026.py'))
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)


def source():
    doc=fitz.open()
    for i in range(17): doc.new_page(width=595.28,height=841.89)
    def put(i,text,x=60,y=60): doc[i].insert_text((x,y),text,fontsize=8)
    put(0,'2026 Individual Questions 100 minutes')
    for i,n in enumerate([1]*4+[2]*4): put(0,f'[{n} marks]' if n!=1 else '[1 mark]',60,90+i*20)
    for i,n in enumerate([3]*4+[4]*4): put(1,f'[{n} marks]',60,90+i*20)
    put(2,"2026 Team Question 50 minutes Knight's Tour")
    put(4,'Individual Questions Solutions')
    for i,n in enumerate(m.ANSWERS): put(4+i//2,f'{i+1}. Answer: {n}.',60,100+i%2*20)
    put(13,"Team Question Solutions Knight's Tour")
    for regions in [m.Q,m.S]:
        for label,boxes in regions.items():
            for i,b in enumerate(boxes):
                p,x0,y0,x1,y1=b
                put(p-1,f'{label}. Synthetic region {i}',(x0+10)*595.28/1024,(y0+24)*841.89/1447)
    # Deliberately mark a drawing to test render parity, not just text.
    doc[3].draw_rect(fitz.Rect(100,100,130,130),fill=(.4,.4,.4))
    data=doc.tobytes();doc.close();return data

class Tests(unittest.TestCase):
    def test_verified_split(self):
        with fitz.open(stream=source(),filetype='pdf') as d:
            m.verify_source(d)
            q=m.split(d,0,3,[[1,'Individual',1],[1,'Team',3]])
            s=m.split(d,4,16,[[1,'Individual',1],[1,'Team',10]])
            with fitz.open(stream=q,filetype='pdf') as a,fitz.open(stream=s,filetype='pdf') as b:
                self.assertEqual((len(a),len(b)),(4,13));self.assertEqual(b.get_toc()[1][2],10)
    def test_mapping(self):
        with fitz.open(stream=source(),filetype='pdf') as d:
            t,s=m.mappings(d)
            self.assertEqual(t['minutes'],50);self.assertIsNone(t['marks']);self.assertEqual(t['entries'],8)
            self.assertEqual([q['id'] for q in t['content']],list(s))
            self.assertEqual([[p[0] for p in k['pages']] for k in s.values()],[[10],[10],[10],[10,11],[11],[11],[11,12],[12,13]])
            self.assertTrue(all(p[0] in (3,4) for q in t['content'] for p in q['pages']))
    def test_reject_wrong_length(self):
        with fitz.open(stream=source(),filetype='pdf') as d:
            d.delete_page(16)
            with self.assertRaisesRegex(ValueError,'17-page'):m.verify_source(d)
    def test_reject_wrong_key(self):
        with fitz.open(stream=source(),filetype='pdf') as d:
            d[4].add_redact_annot(fitz.Rect(50,85,200,105));d[4].apply_redactions()
            with self.assertRaisesRegex(ValueError,'answer key'):m.verify_source(d)
    def test_reject_missing_crop(self):
        with fitz.open(stream=source(),filetype='pdf') as d:
            d[3].add_redact_annot(fitz.Rect(0,650,595,842));d[3].apply_redactions()
            with self.assertRaisesRegex(ValueError,'crop'):m.mappings(d)

if __name__=='__main__':unittest.main(verbosity=2)
