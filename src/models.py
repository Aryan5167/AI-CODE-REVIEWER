from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, Text, BigInteger, DateTime, UniqueConstraint, Index
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector
from src.database import Base


class Repository(Base):
    __tablename__ = "repositories"

    id = Column(Integer, primary_key=True, index=True)
    platform = Column(String, nullable=False, index=True)  # "github" or "gitlab"
    platform_repo_id = Column(BigInteger, index=True)
    name = Column(String, nullable=False)
    owner = Column(String, nullable=False)
    installation_id = Column(String, nullable=True)  # GitHub App installation ID or GitLab token ref
    is_active = Column(Boolean, default=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("platform", "platform_repo_id", name="uix_platform_repo"),
    )

    pull_requests = relationship("PullRequest", back_populates="repo", cascade="all, delete-orphan")


class PullRequest(Base):
    __tablename__ = "pull_requests"

    id = Column(Integer, primary_key=True, index=True)
    repo_id = Column(Integer, ForeignKey("repositories.id"), nullable=False)
    pr_number = Column(Integer, nullable=False)
    title = Column(String)
    last_commit_hash = Column(String)
    status = Column(String, default="open")

    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("repo_id", "pr_number", name="uix_repo_pr_number"),
    )

    repo = relationship("Repository", back_populates="pull_requests")
    reviews = relationship("ReviewLog", back_populates="pr", cascade="all, delete-orphan")


class ReviewLog(Base):
    __tablename__ = "review_logs"

    id = Column(Integer, primary_key=True, index=True)
    pr_id = Column(Integer, ForeignKey("pull_requests.id"), nullable=False)
    commit_hash = Column(String, index=True)
    file_path = Column(String, nullable=False)
    line_number = Column(Integer, nullable=False)

    comment_text = Column(Text, nullable=False)
    severity = Column(String, nullable=False)
    tool_source = Column(String, nullable=False)

    code_hash = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    pr = relationship("PullRequest", back_populates="reviews")


class CodeChunk(Base):
    """Stores indexed code chunks with embeddings for RAG retrieval."""
    __tablename__ = "code_chunks"

    id = Column(Integer, primary_key=True, index=True)
    repo_id = Column(Integer, ForeignKey("repositories.id"), nullable=False)
    file_path = Column(String, nullable=False)
    chunk_name = Column(String)          # function/class name
    node_type = Column(String)           # function, class, method, module
    language = Column(String)
    line_start = Column(Integer)
    line_end = Column(Integer)
    content = Column(Text, nullable=False)
    content_hash = Column(String(64), nullable=False)  # SHA-256 for incremental indexing
    embedding = Column(Vector(768))      # pgvector column (nomic-embed-text = 768 dims)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_chunk_repo_file", "repo_id", "file_path"),
        Index("ix_chunk_repo_lang", "repo_id", "language"),
        Index("ix_chunk_content_hash", "content_hash"),
    )

    repo = relationship("Repository")
