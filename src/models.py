from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, Text, BigInteger, DateTime, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from src.database import Base

class Repository(Base):
    __tablename__ = "repositories"

    id = Column(Integer, primary_key=True, index=True)
    github_repo_id = Column(BigInteger, unique=True, index=True)
    name = Column(String, nullable=False)
    owner = Column(String, nullable=False)
    installation_id = Column(BigInteger, nullable=False)
    is_active = Column(Boolean, default=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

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

    # Ensure we don't have duplicate PR records for the same repo
    __table_args__ = (
        UniqueConstraint('repo_id', 'pr_number', name='uix_repo_pr_number'),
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
    tool_source = Column(String, nullable=False) # e.g., "groq-llama3"
    
    code_hash = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    pr = relationship("PullRequest", back_populates="reviews")