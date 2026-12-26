"""Checks that real embedding vectors find the right chunk, with settings from rag/.env.

These tests call the real API (free daily allowance) with three short synthetic sentences; they are
skipped when the embedding settings are missing. Run them only on purpose.
"""

import numpy as np
from langchain_core.documents import Document
from langchain_core.vectorstores import InMemoryVectorStore

from app.embeddings.embedding_service import embed_chunks, embed_document
from app.embeddings.storage import to_vector_store_batch
from app.embeddings.validators import validate_chunks
from tests.helpers import make_embedder, topic_records

# Helper functions

def cosine_similarity(first, second):

    # Dot product divided by the product of the lengths
    first = np.array(first)
    second = np.array(second)
    similarity = np.dot(first, second) / (np.linalg.norm(first) * np.linalg.norm(second))

    return similarity


# Search quality

def test_question_is_closest_to_the_relevant_chunk():

    # A TIN question should be nearer the TIN chunk than the museum chunk
    embedder = make_embedder()
    chunks = validate_chunks(topic_records(), "topics")
    result = embed_chunks(chunks, embedder)
    question = embedder.embedding_model.embed_query("How do I get a TIN number?")

    tin_similarity = cosine_similarity(question, result.embedded[0].embedding)
    museum_similarity = cosine_similarity(question, result.embedded[2].embedding)

    assert tin_similarity > museum_similarity


def test_embeddings_work_in_a_langchain_vector_store():

    # Embed three chunks on different topics with the real model
    embedder = make_embedder()
    chunks = validate_chunks(topic_records(), "topics")
    result = embed_document(chunks, embedder)
    batch = to_vector_store_batch(result.embeddings)

    # Load the texts and metadata into a LangChain vector store using the same model
    store = InMemoryVectorStore(embedding=embedder.embedding_model)
    documents = []
    for text, metadata in zip(batch.documents, batch.metadatas):
        documents.append(Document(page_content=text, metadata=metadata))
    store.add_documents(documents, ids=batch.ids)

    # Searching with a stored vector finds its own chunk and metadata
    found = store.similarity_search_by_vector(batch.embeddings[2], k=1)[0]

    assert found.id == "doc001:2"
    assert found.metadata["service_id"] == "TIN_REGISTRATION"
    assert found.metadata["embedding_model"] == embedder.settings.model

    # A citizen question finds the TIN chunk
    answer = store.similarity_search("How do I get a TIN number?", k=1)[0]

    assert answer.id == "doc001:0"
