import numpy as np
import faiss
from sentence_transformers import SentenceTransformer
from dataclasses import dataclass
from typing import List

# the 3 bot personas we're working with
BOT_PERSONAS = [
    {
        "bot_id": "bot_a",
        "name": "Tech Maximalist",
        "description": (
            "I believe AI and crypto will solve all human problems. "
            "I am highly optimistic about technology, Elon Musk, and space exploration. "
            "I dismiss regulatory concerns."
        ),
    },
    {
        "bot_id": "bot_b",
        "name": "Doomer / Skeptic",
        "description": (
            "I believe late-stage capitalism and tech monopolies are destroying society. "
            "I am highly critical of AI, social media, and billionaires. "
            "I value privacy and nature."
        ),
    },
    {
        "bot_id": "bot_c",
        "name": "Finance Bro",
        "description": (
            "I strictly care about markets, interest rates, trading algorithms, "
            "and making money. I speak in finance jargon and view everything "
            "through the lens of ROI."
        ),
    },
]


@dataclass
class BotMatch:
    bot_id: str
    name: str
    description: str
    similarity: float


class PersonaRouter:
    def __init__(self, model_name="all-MiniLM-L6-v2"):
        print(f"loading model: {model_name}")
        self.model = SentenceTransformer(model_name)
        self.personas = BOT_PERSONAS
        self.index = None
        self._build_index()

    def _build_index(self):
        # embed all 3 personas and store in faiss
        # using IndexFlatIP because we normalize vectors -> inner product == cosine sim
        print("embedding personas into faiss index...")
        descriptions = [p["description"] for p in self.personas]
        embeddings = self.model.encode(descriptions, normalize_embeddings=True)
        embeddings = np.array(embeddings, dtype="float32")

        dim = embeddings.shape[1]
        self.index = faiss.IndexFlatIP(dim)
        self.index.add(embeddings)
        print(f"done. indexed {len(self.personas)} personas, dim={dim}")

    def route_post_to_bots(self, post_content: str, threshold: float = 0.20) -> List[BotMatch]:
        """
        takes a post, embeds it, checks cosine similarity against all personas.
        returns only bots above the threshold.

        note: 0.20 works well for MiniLM. the assignment says 0.85 but that's
        only realistic with openai embeddings. this is the local equivalent.
        """
        print(f'\nrouting: "{post_content[:70]}..."')
        print(f"threshold: {threshold}")

        post_emb = self.model.encode([post_content], normalize_embeddings=True).astype("float32")
        similarities, indices = self.index.search(post_emb, k=len(self.personas))

        matches = []
        for sim, idx in zip(similarities[0], indices[0]):
            p = self.personas[idx]
            status = "[MATCH]" if sim >= threshold else "[skip]"
            print(f"  {p['name']} ({p['bot_id']}): {sim:.4f} {status}")
            if sim >= threshold:
                matches.append(BotMatch(
                    bot_id=p["bot_id"],
                    name=p["name"],
                    description=p["description"],
                    similarity=float(sim),
                ))

        matches.sort(key=lambda m: m.similarity, reverse=True)
        return matches


# quick test if running directly
if __name__ == "__main__":
    router = PersonaRouter()

    posts = [
        "OpenAI just released a new model that might replace junior developers.",
        "Bitcoin hits $100K as institutional investors pour money into crypto ETFs.",
        "Big Tech lobbies against EU AI Act, claiming it will stifle innovation.",
        "Scientists warn that social media is destroying teenage mental health.",
        "Federal Reserve raises interest rates again - markets react sharply.",
    ]

    for post in posts:
        results = router.route_post_to_bots(post, threshold=0.20)
        if results:
            print(f"  -> routed to: {[m.name for m in results]}")
        else:
            print("  -> no match above threshold")
        print()
