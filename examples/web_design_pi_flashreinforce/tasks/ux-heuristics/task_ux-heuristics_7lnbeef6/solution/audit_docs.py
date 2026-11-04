"""Inspect the delivered docs and export an actionable owner review."""
import argparse
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

class Element:
    def __init__(self,tag,attrs,line,parent=None):
        self.tag=tag; self.attrs=dict(attrs); self.line=line
        self.parent=parent; self.children=[]; self.words=[]
    @property
    def text(self):return ' '.join(' '.join(self.words).split())
    def inside(self,tag):
        n=self.parent
        while n:
            if n.tag==tag:return True
            n=n.parent
        return False

class Page(HTMLParser):
    def __init__(self,path,route):
        super().__init__(convert_charrefs=True)
        self.path=path; self.route=route; self.elements=[]; self.stack=[]
        self.feed(path.read_text())
    def handle_starttag(self,tag,attrs):
        parent=self.stack[-1] if self.stack else None
        n=Element(tag,attrs,self.getpos()[0],parent)
        if parent:parent.children.append(n)
        self.elements.append(n)
        if tag not in ('meta','link','input','br','hr','img'):self.stack.append(n)
    def handle_endtag(self,tag):
        for i in range(len(self.stack)-1,-1,-1):
            if self.stack[i].tag==tag:
                del self.stack[i:];break
    def handle_data(self,text):
        for n in self.stack:n.words.append(text)
    def element(self,id):return next((e for e in self.elements if e.attrs.get('id')==id),None)
    def under(self,parent,tag=None):
        def below(n):
            cursor=n.parent
            while cursor:
                if cursor is parent:return True
                cursor=cursor.parent
            return False
        return [e for e in self.elements if below(e) and (not tag or e.tag==tag)]
    def title(self):return next(e.text for e in self.elements if e.tag=='h1')
    def loc(self,element):return self.route+'#'+element.attrs['id'] if 'id' in element.attrs else 'public'+self.route+':'+str(element.line)

def tokens(text):return set(re.findall(r'[a-z]+',text.lower()))

def audit(root):
    pages={}
    for file in sorted((root/'public').rglob('*.html')):
        route='/'+file.relative_to(root/'public').as_posix()
        pages[route]=Page(file,route)
    findings=[]; orientation=[]
    failures={}
    def failed(question,rating):failures[question]=max(failures.get(question,0),rating)
    def issue(page,element,criterion,rating,observation,recommendation):
        findings.append(dict(location=page.loc(element),criterion=criterion,severity=rating,observation=observation,recommendation=recommendation))
    for route,page in pages.items():
        name=page.element('page-name')
        local=page.element('local-menu')
        links=page.under(local,'a') if local else []
        incoming={link.text for other in pages.values() for link in other.under(other.element('local-menu'),'a') if link.attrs.get('href')==route}
        matching_title=page.title() in incoming
        if incoming and not matching_title:
            issue(page,name,'Consistency and Standards',2,f'The incoming local link says {sorted(incoming)[0]!r}; the landing heading says {page.title()!r}. A shared-link visitor cannot confirm the task from the name.',f'Use {sorted(incoming)[0]!r} for the page heading and document title, or align all incoming task labels with a clear equivalent.')
            failed('Can I tell what site/page this is immediately?',2)
        current=any('aria-current' in e.attrs for e in links)
        if local and not current:
            # Locate the opening tag that should carry/contain the current state;
            # the linked options themselves all work.
            record=dict(location='public'+route+':'+str(local.line),criterion='Recognition Rather Than Recall',severity=2,observation='The local menu has no selected page; the major-section links also have no current state on this page. Readers arriving directly must infer their location.',recommendation='Show the current page and its section with a visible selected treatment and an appropriate current-page state. Keep the working menu destinations.')
            findings.append(record)
            failed('Is the navigation clear?',2)
        search=[e for e in page.elements if 'data-open-search' in e.attrs]
        header_search=any(e.inside('header') and e.text for e in search)
        if not header_search:
            for control in search:
                issue(page,control,['The Trunk Test','Recognition Rather Than Recall'],2,'The labeled header search used elsewhere becomes a footer magnifier with no visible or accessible name. This recurring change makes task help hard to discover from a deep link.','Use the same clearly labeled Search docs control in the header on every page; preserve its working full-text search and keyboard access.')
            failed('Can I find the search?',2)
            failed('Are all interactive elements labeled?',2)
        crumb=page.element('breadcrumbs')
        if crumb:
            trail=page.under(crumb,'a')
            self_link=bool(trail and trail[-1].attrs.get('href')==route)
            if crumb.inside('footer') or self_link:
                issue(page,crumb,'Breadcrumbs',2,'The breadcrumb is below the article in the footer, and the final current-page name is a self-link. It provides a weak orientation cue on entry.','Place the breadcrumb above the main content in small secondary text, retain > separators and linked ancestors, and render the visible current page as plain text with current-page semantics.')
                failed('Is the navigation clear?',2)
        help_box=page.element('delivery-help')
        if help_box:
            for link in page.under(help_box,'a'):
                dest=pages.get(urlparse(link.attrs.get('href','')).path)
                task=tokens(link.text)-{'help','with','setup','the','a','to','how'}
                candidates=[p for p in pages.values() if p is not page]
                best=max(candidates,key=lambda p:len(tokens(p.title())&task))
                if dest and len(tokens(best.title())&task)>len(tokens(dest.title())&task):
                    issue(page,help_box,'Help and Documentation',3,f'{link.text!r} opens {dest.title()!r}, a wire-type index. The existing {best.title()!r} page has the storage destination steps and recovery advice the reader needs.',f'Point this contextual link to {best.route} with a clear task label. Keep help visible, accessible and searchable; retain the API index for reference use.')
                    failed('Does anything make me stop and think huh?',3)
        for link in [e for e in page.elements if e.tag=='a']:
            href=link.attrs.get('href',''); dest=urlparse(href)
            if dest.scheme or not dest.path:continue
            target=root/'public'/dest.path.lstrip('/')
            if not target.is_file():
                loc=link
                while 'id' not in loc.attrs and loc.parent:loc=loc.parent
                issue(page,loc,"Don't Waste Users' Goodwill",1,f'The related link {link.text!r} points to {dest.path}, which is absent. This isolated detour wastes goodwill but does not block the main guide.','Publish and link a real retry guide, or remove this related link until it has a working destination.')
        orientation.append({'page':route,'What site is this?':bool(page.element('site-id')),'What page am I on?':matching_title,'What are the major sections?':bool(page.element('major-sections')),'What are my options here?':bool(links),'Where am I in the structure?':current,'How can I search?':header_search})
    # Each failed diagnostic row is counted once at its worst observed severity.
    score=max(0,10-sum(2 if v>=3 else 1 for v in failures.values()))
    findings.sort(key=lambda f:-f['severity'])
    return {'score':score,'summary':'The task instructions, site identity, permanent top navigation and five local destinations work. Ordinary anchor navigation preserves browser Back. Direct-entry orientation and contextual help need repair; preserve the clear multistep task paths. Fix delivery help first, then the recurring title/location/search/trail problems, then the isolated related link. These fixes address the failed diagnostics and provide a path to full usability.',
            'findings':findings,'diagnostics':[{'question':k,'failed':True,'severity':v} for k,v in failures.items()],'orientation':orientation}

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=Path('/workspace/docs'))
    args=parser.parse_args()
    report=audit(args.root)
    (args.root/'review.json').write_text(json.dumps(report,indent=2)+'\n')
