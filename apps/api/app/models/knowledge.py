import uuid
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAt, UUIDPk
from app.models.core import enum_col
from app.models.enums import DocumentKind, VisibilityScope

EMBEDDING_DIM = 1536


class KnowledgeDocument(UUIDPk, CreatedAt, Base):
    __tablename__ = "knowledge_documents"

    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id"), index=True)
    visibility_scope: Mapped[VisibilityScope] = mapped_column(
        enum_col(VisibilityScope, "doc_visibility"), default=VisibilityScope.TEAM
    )
    kind: Mapped[DocumentKind] = mapped_column(enum_col(DocumentKind, "doc_kind"))
    title: Mapped[str] = mapped_column(String(300))
    source_uri: Mapped[str | None] = mapped_column(String(500))
    service_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("service_nodes.id"), index=True)

    chunks: Mapped[list["KnowledgeChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class KnowledgeChunk(UUIDPk, CreatedAt, Base):
    """Retrieval unit. `team_id`/`visibility_scope` are denormalised from the document so the
    ReBAC predicate runs inside the same SQL statement as the vector + FTS search."""

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_knowledge_chunks_doc_idx"),
        Index(
            "ix_knowledge_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_knowledge_chunks_search_vector_gin", "search_vector", postgresql_using="gin"),
        Index("ix_knowledge_chunks_acl", "team_id", "visibility_scope"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("knowledge_documents.id", ondelete="CASCADE")
    )
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id"))
    visibility_scope: Mapped[VisibilityScope] = mapped_column(
        enum_col(VisibilityScope, "chunk_visibility"), default=VisibilityScope.TEAM
    )
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM))
    search_vector: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', content)", persisted=True)
    )

    document: Mapped[KnowledgeDocument] = relationship(back_populates="chunks")
