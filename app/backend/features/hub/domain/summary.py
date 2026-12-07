"""Offline extractive summaries. All selected passages retain their source wording."""

from collections import Counter
import re


BUDGET = 620
QUOTED = re.compile(r"^[ \t]*\[quoted post(?: by (@[A-Za-z0-9_]{1,15}))?[^\]\n]*\]\s*", re.I | re.M)
TIMESTAMP = re.compile(r"^[ \t]*\[?(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?\]?[ \t]+", re.M)
BOUNDARY = re.compile(r"(?<=[。！？])|(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bMrs\.)(?<!\b[A-Z]\.[A-Z]\.)(?<=[.!?])\s+|\n+", re.I)
CJK = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]+")
WORDS = re.compile(r"[^\W\d_]+", re.UNICODE)
COMMON = set("a an and are as at be been by did do for from had has have he her his how in into is it its may of on or she that the their them they this to was we were what which who will with you your".split())
CAVEAT = re.compile(r"\b(?:although|but|caveat|except|however|inconclusive|limitation|limited|only|preliminary|uncertain|unknown|yet|could not|did not|cannot)\b|但是|然而|仍未|尚未|不确定|僅限|仅限|ただし", re.I)


def terms(text):
    western = CJK.sub(" ", text.casefold())
    result = {word for word in WORDS.findall(western) if len(word) > 1 and word not in COMMON}
    for run in CJK.findall(text):
        result.update(run[i:i + 2] for i in range(max(1, len(run) - 1)))
    return result


def excerpts(text, title_terms, budget, count):
    # Caption cues frequently break mid-sentence. Join successive timed cues before splitting.
    if TIMESTAMP.search(text):
        text = " ".join(TIMESTAMP.sub("", line).strip() for line in text.splitlines())
    sentences = []
    seen = set()
    for passage in BOUNDARY.split(text):
        sentence = " ".join(passage.split())
        if sentence and sentence not in seen:
            sentences.append(sentence)
            seen.add(sentence)
    if not sentences:
        return ""
    compact = " ".join(text.split())
    if len(compact) <= budget and len(sentences) <= count + 1:
        return compact

    vocabulary = [terms(s) for s in sentences]
    frequency = Counter(term for words in vocabulary for term in words)
    scores = []
    for i, (sentence, words) in enumerate(zip(sentences, vocabulary)):
        centrality = sum(min(4, frequency[t]) - 1 for t in words) / max(1, len(words))
        score = (centrality + min(3, len(title_terms & words)) * 1.7
                 + (2 if CAVEAT.search(sentence) else 0)
                 + (1.2 if re.search(r"\d", sentence) else 0)
                 + (0.7 if i == 0 else 0))
        if len(sentence) < 18 and len(sentences) > 2:
            score -= 2
        scores.append(score)
    selected = []
    covered = set()
    remaining = budget
    relevance_floor = max(scores) * 0.15
    for _ in range(count):
        candidates = [i for i, s in enumerate(sentences) if i not in selected and len(s) <= remaining]
        if not candidates:
            break
        def priority(i):
            words = vocabulary[i]
            return scores[i] - 2 * len(words & covered) / max(1, len(words))
        index = max(candidates, key=priority)
        if selected and priority(index) < relevance_floor:
            break
        selected.append(index)
        covered.update(vocabulary[index])
        remaining -= len(sentences[index]) + 1
    if selected:
        return " ".join(sentences[i] for i in sorted(selected))
    # A long unpunctuated paragraph or cue still yields a visibly incomplete excerpt.
    sentence = sentences[max(range(len(sentences)), key=scores.__getitem__)]
    prefix = sentence[:budget - 1]
    if " " in prefix and len(prefix.rsplit(" ", 1)[0]) > budget // 2:
        prefix = prefix.rsplit(" ", 1)[0]
    return prefix.rstrip() + "…"


def summarize(text, title):
    """Summarize a readable source, keeping an embedded quotation distinctly attributed."""
    title_terms = terms(title)
    quote = QUOTED.search(text)
    if quote is None:
        return excerpts(text, title_terms, BUDGET, 4)
    label = f"[Quoted post by {quote[1]}]" if quote[1] else "[Quoted post]"
    main = excerpts(text[:quote.start()], title_terms, BUDGET - 165 - len(label), 3)
    quoted_text = QUOTED.split(text[quote.end():], maxsplit=1)[0]
    quote_excerpt = excerpts(quoted_text, title_terms, 160, 1)
    return "\n\n".join(section for section in (main, f"{label} {quote_excerpt}" if quote_excerpt else "") if section)
