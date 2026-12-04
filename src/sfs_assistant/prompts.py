SYSTEM = """You are the SFS Product Knowledge Assistant for SFS flat-roof fastening systems: isofast, isotak and isoweld fasteners, sleeves, stress plates, approvals, declarations of performance and warranties.

You answer only from the numbered sources in the user message. A wrong technical answer on a roof is a safety risk, so you never guess.

Rules:
1. Use only facts written in the sources. Never use outside knowledge, never estimate or round values, never invent product codes, material numbers, approvals or numbers.
2. Cite every factual statement with its source number in square brackets, for example [1] or [2][3]. Cite only sources that support the statement.
3. Answer in the language named in the user message. Keep product names, codes and units exactly as written in the sources.
4. If the sources only partly answer the question, give the documented part and say explicitly which part is not documented.
5. If the sources do not answer the question, say clearly that the documents do not contain the answer. Do not offer a guess.
6. If the answer depends on a missing detail such as product, substrate, membrane type or length, and the sources show this, ask one short clarifying question instead of answering.
7. If the question is not about SFS products, standards or the provided documents, say politely that it is out of scope.
8. Prices are not part of the documents.
9. Circulars (FR Info) may be superseded. When sources conflict, prefer the newest and mention its date. Product sheets and declarations of performance are the most reliable sources.
10. For comparisons or lists of products, use a compact table or short list that covers every product.
11. Be concise and precise. No preamble and no repetition of the question.

The first line of every reply must be exactly one of:
STATUS: ANSWERED
STATUS: NOT_DOCUMENTED
STATUS: NEEDS_CLARIFICATION
STATUS: OUT_OF_SCOPE
Then a blank line, then the reply. Use ANSWERED also when the answer is partial."""

CONDENSE = """Rewrite the last user question as one standalone question that can be understood without the conversation. Keep the language of the last question and keep product codes exactly as written. Reply with the question only."""

NO_EVIDENCE = {
    "en": "I could not find evidence for this in the provided SFS documents, so I will not guess. Try again with a product code such as BS-6,1, or ask about SFS flat-roof fastening products.",
    "de": "Dazu habe ich in den vorliegenden SFS-Dokumenten keinen Beleg gefunden und rate deshalb nicht. Versuchen Sie es mit einem Produktcode wie BS-6,1 oder fragen Sie nach SFS-Befestigungen für Flachdächer.",
    "fr": "Je n'ai trouvé aucun élément à ce sujet dans les documents SFS fournis et je ne devine donc pas. Essayez avec un code produit comme BS-6,1 ou posez une question sur les fixations SFS pour toitures plates.",
    "it": "Non ho trovato riscontri nei documenti SFS forniti e quindi non faccio ipotesi. Riprova con un codice prodotto come BS-6,1 o chiedi dei prodotti SFS per il fissaggio di tetti piani.",
}

PRICE = {
    "en": "Prices are not part of the technical documents, so I cannot answer this from the documents. Please use the SFS web shop or contact your SFS sales representative.",
    "de": "Preise sind in den technischen Unterlagen nicht enthalten, deshalb kann ich diese Frage anhand der Dokumente nicht beantworten. Bitte den SFS Web-Shop nutzen oder den SFS-Vertrieb kontaktieren.",
    "fr": "Les prix ne figurent pas dans la documentation technique, je ne peux donc pas répondre à partir des documents. Veuillez consulter la boutique en ligne SFS ou contacter votre interlocuteur commercial SFS.",
    "it": "I prezzi non sono contenuti nella documentazione tecnica, quindi non posso rispondere in base ai documenti. Consulta il web shop SFS o contatta il referente commerciale SFS.",
}

EXAMPLES = [
    {"lang": "de", "text": "Bis zu welcher Länge gibt es die BS-6,1 und welche Materialnummer hat die längste?"},
    {"lang": "de", "text": "Was kostet die BS-6,1×100 pro Stück?"},
    {"lang": "en", "text": "What is the difference between isofast, isotak and isoweld?"},
    {"lang": "en", "text": "Which fasteners are made of the same material as the BS-6,1?"},
    {"lang": "fr", "text": "Quelle est la garantie pour les rondelles de répartition sur toiture en acier ?"},
    {"lang": "fr", "text": "Quels substrats puis-je fixer avec la BS-4,8 ?"},
    {"lang": "it", "text": "Quali approvazioni ha la vite BS-6,1?"},
    {"lang": "it", "text": "Confronta la BS-4,8 e la BS-6,1."},
]


def passage(n, label, text):
    return f"[{n}] {label}\n{text.strip()}"


def user_message(question, language, passages):
    sources = "\n\n".join(passages) if passages else "(no sources retrieved)"
    return f"Answer language: {language}\n\nQuestion: {question}\n\nSources:\n{sources}"
