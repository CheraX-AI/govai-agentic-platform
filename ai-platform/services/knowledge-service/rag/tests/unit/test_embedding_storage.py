"""Tests for app/embeddings/storage.py: the vector-store input built from a document's embeddings."""

from app.embeddings.storage import to_vector_store_batch
from app.embeddings.validators import METADATA_VALUE_TYPES
from tests.helpers import TEST_MODEL, make_document_embeddings


# Vector database output

def test_vector_store_batch_has_chromadb_shape():

    # Build the parallel lists for collection.add()
    batch = to_vector_store_batch(make_document_embeddings(3))

    assert batch.ids == ["doc001:0", "doc001:1", "doc001:2"]
    assert len(batch.embeddings) == len(batch.documents) == len(batch.metadatas) == 3
    assert batch.documents[0] == "TIN registration step 0 for taxpayers."

    # Metadata keeps the ownership fields and names the model, using only storable types
    for metadata in batch.metadatas:
        assert metadata["department_id"] == "IRD"
        assert metadata["embedding_model"] == TEST_MODEL
        for value in metadata.values():
            assert isinstance(value, METADATA_VALUE_TYPES)


def test_vector_store_batch_does_not_change_the_records():

    # The model name is added to a copy, not to the record's own metadata
    document_embeddings = make_document_embeddings(1)

    to_vector_store_batch(document_embeddings)

    assert "embedding_model" not in document_embeddings.records[0].metadata

