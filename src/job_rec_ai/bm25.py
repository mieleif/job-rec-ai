"""BM25 (Okapi), écrit à la main : TF-IDF avec saturation et normalisation de longueur.

    score(Q, D) = Σ_{w ∈ Q} idf(w) · f(w,D)·(k1 + 1) / (f(w,D) + k1·(1 − b + b·|D|/avgdl))

- k1 : saturation. Le poids d'un mot plafonne à (k1 + 1)·idf : la 10ᵉ mention de « Python »
  n'apporte presque plus rien (TF-IDF, lui, croît linéairement).
- b : normalisation de longueur, de 0 (aucune) à 1 (complète). Une offre deux fois plus
  longue que la moyenne contient tout deux fois plus, par simple volume.
- idf = ln(1 + (N − df + 0.5) / (df + 0.5)) : la variante de Lucene, toujours positive (l'idf
  « classique » de Robertson devient négatif pour un mot présent dans plus de la moitié des
  documents).

Index inversé : pour chaque mot, les documents qui le contiennent et leurs comptes. Un mot
de la requête ne touche que ses documents : c'est ce qui rend BM25 rapide sur des millions
d'offres.

Mémoire : deux tableaux pour tout l'index (le format CSR des matrices creuses), et non deux
par mot. Avec 200 000 mots distincts, dont beaucoup ne sont vus qu'une fois, l'en-tête de chaque
petit tableau pesait plus que son contenu, sur un VPS où l'API est plafonnée.
"""

import math
from array import array
from collections import Counter
from collections.abc import Iterable

import numpy as np

K1 = 1.2   # valeurs par défaut de Lucene / Elasticsearch
B = 0.75


class BM25:
    def __init__(self, docs: Iterable[list[str]], k1: float = K1, b: float = B):
        """`docs` : les mots de chaque document ; un générateur évite de tous les garder."""
        self.k1, self.b = k1, b
        self._words: dict[str, int] = {}  # mot → son numéro
        word_ids, doc_ids, counts, lengths = array("i"), array("i"), array("i"), array("i")
        for i, doc in enumerate(docs):
            lengths.append(len(doc))
            for word, count in Counter(doc).items():
                word_ids.append(self._words.setdefault(word, len(self._words)))
                doc_ids.append(i)
                counts.append(count)
        self.n = len(lengths)
        self.lengths = np.array(lengths, dtype=float)
        self.avgdl = self.lengths.mean() if self.n else 0.0
        by_word = np.array(word_ids, dtype=np.int32)
        # Tri stable : les documents d'un mot restent dans l'ordre
        order = np.argsort(by_word, kind="stable")
        self._docs = np.array(doc_ids, dtype=np.int32)[order]
        self._counts = np.array(counts, dtype=np.int32)[order]
        # Les documents du mot k : de _starts[k] à _starts[k + 1]
        self._starts = np.concatenate(
            [[0], np.cumsum(np.bincount(by_word, minlength=len(self._words)))])

    def _postings(self, word: str) -> tuple[np.ndarray, np.ndarray]:
        """(documents qui contiennent le mot, combien de fois chacun) ; vides s'il est inconnu."""
        k = self._words.get(word)
        where = slice(0, 0) if k is None else slice(self._starts[k], self._starts[k + 1])
        return self._docs[where], self._counts[where]

    def idf(self, word: str) -> float:
        df = len(self._postings(word)[0])
        return math.log(1 + (self.n - df + 0.5) / (df + 0.5))

    def scores(self, query: list[str]) -> np.ndarray:
        """Le score BM25 de chaque document pour la requête (un mot répété compte autant de
        fois : à dédoublonner en amont si on ne le veut pas)."""
        scores = np.zeros(self.n)
        # Dénominateur de longueur, calculé une fois pour tous les documents
        norm = self.k1 * (1 - self.b + self.b * self.lengths / (self.avgdl or 1))
        for word, q_count in Counter(query).items():
            ids, tf = self._postings(word)
            scores[ids] += q_count * self.idf(word) * tf * (self.k1 + 1) / (tf + norm[ids])
        return scores

    def matched_words(self, query: list[str]) -> np.ndarray:
        """Pour chaque document, combien de mots distincts de la requête il contient."""
        counts = np.zeros(self.n, dtype=int)
        for word in set(query):
            counts[self._postings(word)[0]] += 1
        return counts
