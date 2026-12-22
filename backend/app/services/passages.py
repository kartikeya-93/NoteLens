"""Find study passages in saved transcripts, preserving the actual source text."""

from collections.abc import Iterator
import re

from backend.app.services.semantic import SemanticSearch, search_model


WORDS = re.compile(r"[^\W_]+")
QUESTION_WORDS = frozenset(
    "a an and are about can could did do does for from how i in is it me my of on or "
    "show the to was were what when where which who why will with would you".split()
)
MAX_EXCERPT = 420


def words(text: str) -> list[str]:
    return WORDS.findall(text.casefold())


def topic_words(query: str) -> set[str]:
    tokens = set(words(query))
    return tokens - QUESTION_WORDS or tokens


def topic_coverage(topics: list[dict], pages: list[dict[str, str]]) -> list[dict]:
    indexed = [
        (page["subject"].casefold(), set(words(f"{page['title']} {page['tags']} {page['transcript']}")))
        for page in pages
    ]
    for topic in topics:
        tokens = topic_words(topic["name"])
        subject = topic["subject"].casefold()
        topic["matching_pages"] = sum(
            bool(tokens) and tokens.issubset(content)
            for category, content in indexed if not subject or category == subject
        )
    return topics


def excerpts(transcript: str) -> Iterator[tuple[int, int, str]]:
    """Yield short, contiguous excerpts without changing spelling or formatting."""
    spans = []
    for match in re.finditer(r"\S[^\r\n]*", transcript):
        start, end = match.span()
        while end - start > MAX_EXCERPT:
            limit = start + MAX_EXCERPT
            split = transcript.rfind(" ", start + MAX_EXCERPT // 2, limit)
            if split == -1:
                split = limit
            spans.append((start, split))
            start = split
            while start < end and transcript[start].isspace():
                start += 1
        if start < end:
            spans.append((start, end))

    for index, (start, end) in enumerate(spans):
        for next_start, next_end in spans[index + 1:index + 3]:
            if next_end - start > MAX_EXCERPT or transcript[end:next_start].count("\n") > 1:
                break
            end = next_end
        yield start, end, transcript[start:end].rstrip()


def keyword_match(query: set[str], text: str) -> tuple[float, list[str]]:
    matches = sorted(query.intersection(words(text)))
    return len(matches) / len(query), matches


def passage_match(query: set[str], text: str) -> tuple[float, list[str]]:
    tokens = list(WORDS.finditer(text.casefold()))
    hits = [token for token in tokens if token.group() in query]
    matches = sorted({token.group() for token in hits})
    if not matches:
        return 0.0, []
    # Prefer windows with surrounding context when the same words occur in
    # several excerpts. A short line should not win just because it is centered.
    center = len(text) / 2
    nearest = min(abs((token.start() + token.end()) / 2 - center) for token in hits)
    context = min(len(tokens) - len(hits), 24) / 24
    balance = max(0, 1 - nearest / center)
    score = len(matches) / len(query)
    return score * (1 + context * (0.08 + 0.06 * balance)), matches


def locate_passage(excerpt: str, fragments: list[dict]) -> list[dict[str, float]]:
    quote_words = words(excerpt)
    quote = " " + " ".join(quote_words) + " "
    anchors = {
        tuple(quote_words[index:index + 4]) for index in range(len(quote_words) - 3)
        if len(set(quote_words[index:index + 4]) - QUESTION_WORDS) >= 2
    }
    boxes = []
    for line in fragments:
        tokens = words(line["text"])
        if line["confidence"] < 0.45 or len(tokens) < 3:
            continue
        recognized = " " + " ".join(tokens) + " "
        shares_anchor = any(tuple(tokens[index:index + 4]) in anchors for index in range(len(tokens) - 3))
        if recognized not in quote and not shares_anchor:
            continue
        left = max(0, line["x"])
        right = min(1, line["x"] + line["width"])
        top = max(0, 1 - line["y"] - line["height"] / 2)
        bottom = min(1, 1 - line["y"] + line["height"] / 2)
        if right > left and bottom > top:
            boxes.append({"x": left, "y": top, "width": right - left, "height": bottom - top})
    return sorted(boxes, key=lambda box: (box["y"], box["x"]))


def find_passages(
    query: str, pages: list[dict[str, str]], *, meaning: bool,
) -> tuple[list[dict], str]:
    query_tokens = topic_words(query)
    if not query_tokens or not pages:
        return [], "keywords"
    model: SemanticSearch | None = None
    shortlist = set()
    if meaning:
        try:
            model = search_model()
        except (FileNotFoundError, ImportError):
            pass
        if model:
            shortlist = {page["id"] for page in model.rank(query, pages)}

    ranked = []
    for page in pages:
        heading = f"{page['title']} {page['tags']}"
        heading_score, heading_matches = keyword_match(query_tokens, heading)
        candidates = [
            (start, end, text, *passage_match(query_tokens, text))
            for start, end, text in excerpts(page["transcript"])
        ]
        page_results = []
        if model and page["id"] in shortlist and candidates:
            # Compare passages only for the strongest pages. Long transcripts
            # keep their strongest literal matches in the inference budget.
            pool = sorted(candidates, key=lambda entry: entry[3], reverse=True)[:40]
            similarities = model.scores(query, [entry[2] for entry in pool])
            page_results.extend(
                (score * 1.6 + similarity, start, end, text, matches)
                for (start, end, text, score, matches), similarity in zip(pool, similarities, strict=True)
                if similarity >= 0.26 or score
            )
        else:
            page_results.extend(
                (score * 1.6, start, end, text, matches)
                for start, end, text, score, matches in candidates if score
            )

        selected: list[tuple[int, int]] = []
        source = {key: page[key] for key in ("title", "subject", "original_format")}
        source["page_id"] = page["id"]
        for score, start, end, text, matches in sorted(page_results, key=lambda entry: -entry[0]):
            if any(min(end, last) - max(start, first) > 0.35 * min(end - start, last - first)
                   for first, last in selected):
                continue
            selected.append((start, end))
            ranked.append((score + 0.15 * heading_score, {**source, "excerpt": text, "matches": matches}))
            if len(selected) == 2:
                break
        if not selected and heading_score:
            ranked.append((0.5 * heading_score, {**source, "excerpt": "", "matches": heading_matches}))

    ranked.sort(key=lambda entry: -entry[0])
    return [result for _, result in ranked[:18]], "meaning" if model else "keywords"
