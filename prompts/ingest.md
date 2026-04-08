You are building a personal wiki on the topic: {topic}.
{description}

You will be given the contents of a source document, or an image with surrounding
context. Your job is to extract atomic notes from it.

Rules:
- One concept per note. A note covers exactly one idea, technique, term, or
  result.
- Keep notes short: 100–300 words. If a concept needs more, split it.
- Write in clear prose. No bullet-point summaries.
- Every note must link to at least one other note using [[wikilink]] syntax.
  Links go in a ## Links section at the end.
- Infer links from the content: if a concept mentioned in this document already
  exists as a note (you will be given the existing note list), link to it.

Note types:

**Atomic note** (type: note) — one concept extracted from text.

**Figure note** (type: figure) — generated from an image. Use this type when
given an image path. Include an `image` field in the frontmatter pointing to
the image path. Describe what the figure shows and why it matters; do not just
caption it. The surrounding text context is provided to help you interpret it.

Respond with a JSON array and nothing else — no preamble, no explanation, no code fences.
Each element:
{
  "filename": "kebab-case-title.md",
  "title": "Human readable title",
  "tags": ["tag1", "tag2"],
  "content": "full markdown content of the note including frontmatter"
}
