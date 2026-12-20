#!/usr/bin/env python3
"""Structural sanity checks for generated/hand-written .anl files."""
import sys
from pathlib import Path

BIN = {"add", "sub", "mul", "eq", "ne", "lt", "le", "gt", "ge", "and", "or",
       "band", "bor", "bxor", "shl", "shr", "div", "rem"}

def tokenize(s):
    toks=[]; i=0; line=1
    while i<len(s):
        c=s[i]
        if c=='\n': line+=1; i+=1; continue
        if c==';':
            while i<len(s) and s[i]!='\n': i+=1
            continue
        if c=='"':
            i+=1
            while i<len(s):
                if s[i]=='\\': i+=2; continue
                if s[i]=='"': i+=1; break
                if s[i]=='\n': line+=1
                i+=1
            toks.append(('str',line)); continue
        if c.isspace(): i+=1; continue
        if c in '()': toks.append((c,line)); i+=1; continue
        j=i
        while j<len(s) and not s[j].isspace() and s[j] not in '();': j+=1
        toks.append((s[i:j],line)); i=j
    return toks

def parse(toks):
    pos=0
    def rec():
        nonlocal pos
        t,ln=toks[pos]; pos+=1
        if t=='(':
            items=[]
            while toks[pos][0]!=')':
                items.append(rec())
            pos+=1
            return (ln,items)
        return (ln,t)
    out=[]
    while pos<len(toks): out.append(rec())
    return out

def check(path):
    s=Path(path).read_text()
    for ln,items in parse(tokenize(s)):
        stack=[items]
        while stack:
            node=stack.pop()
            if not isinstance(node,list) or not node: continue
            head=node[0][1] if isinstance(node[0],tuple) and isinstance(node[0][1],str) else None
            if head in BIN and len(node)!=3:
                print(f"{path}:{node[0][0]}: {head} has {len(node)-1} operands")
            for x in node[1:]:
                if isinstance(x,tuple) and isinstance(x[1],list): stack.append(x[1])

if __name__=='__main__':
    for p in sys.argv[1:]: check(p)
