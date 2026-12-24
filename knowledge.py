"""Lexical retrieval over the original Markdown section boundaries."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import math
import re


STOP = set('как для про при что это еще мне или где когда чем кто под уже сколько можно есть если'.split())


def terms(text):
    return [word[:5] for word in re.findall(r'[\w]+', text.casefold().replace('ё', 'е'))
            if len(word) >= 3 and word not in STOP]


@dataclass(frozen=True)
class Section:
    id: str
    file: str
    title: str
    text: str


class Knowledge:
    def __init__(self, directory: Path):
        self.sections = []
        for file in ('rules.md', 'courses.md'):
            source = (directory / file).read_text(encoding='utf-8-sig')
            for index, chunk in enumerate(re.split(r'^##\s+', source, flags=re.MULTILINE)[1:], 1):
                title, _, text = chunk.partition('\n')
                self.sections.append(Section(f'{file[0]}{index}', file, title.strip(), text.strip()))
        self.index = [Counter(terms(s.title) * 3 + terms(s.text)) for s in self.sections]
        self.frequency = Counter(term for doc in self.index for term in doc)

    def search(self, query, limit=4):
        words = set(terms(query))
        ranked = []
        for section, doc in zip(self.sections, self.index):
            score = sum(math.log1p(doc[word]) * math.log1p(len(self.index) / self.frequency[word])
                        for word in words & doc.keys())
            if score:
                ranked.append((score, section))
        return [section for _, section in sorted(ranked, key=lambda pair: -pair[0])[:limit]]
