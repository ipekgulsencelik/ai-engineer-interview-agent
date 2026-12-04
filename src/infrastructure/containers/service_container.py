from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from src.application.ports.llm_client import LLMClient
from src.application.ports.speech import SpeechToText, TextToSpeech
from src.application.services.voice_service import (
    QuestionSpeechService,
    SpeechToTextService,
)
from src.config.environment import is_production_environment
from src.config.settings import settings
from src.infrastructure.config.app_paths import DEFAULT_QUESTION_BANK_PATH
from src.infrastructure.market.market_data_store import DEFAULT_MARKET_DIR, MarketDataStore
from src.infrastructure.market.market_weights_provider import (
    MarketWeightedQuestionRepository,
    MarketWeightsProvider,
)

if TYPE_CHECKING:
    from src.application.ports.embedding_provider import EmbeddingProvider
    from src.application.services.adaptive_question_selection_service import (
        AdaptiveQuestionSelectionService,
    )
    from src.application.services.answer_evaluation_service import (
        AnswerEvaluationService,
    )
    from src.application.services.cv_analysis_orchestration_service import (
        CVAnalysisOrchestrationService,
    )
    from src.application.graph.interview_graph import InterviewGraphRunner
    from src.application.services.interview_session_service import (
        InterviewSessionService,
    )
    from src.application.services.semantic_question_retrieval_service import (
        SemanticQuestionRetrievalService,
    )
    from src.infrastructure.containers.cv_container import CVContainer
    from src.infrastructure.containers.evaluation_container import EvaluationContainer
    from src.infrastructure.containers.retrieval_container import RetrievalContainer


_FROM_SETTINGS: Any = object()


def _groq_client_factory() -> LLMClient:
    from src.infrastructure.llm.groq_llm_client import GroqLLMClient

    return GroqLLMClient(
        api_key=settings.GROQ_API_KEY,
        model_name=settings.GROQ_MODEL_NAME,
    )


class ServiceContainer:
    """
    Application composition root facade.

    Sub-containers are imported lazily so startup only loads what a request
    needs. Every external dependency can be overridden for tests:

    - llm_client_factory: None -> Groq when GROQ_API_KEY is set, otherwise no
      LLM (offline keyword evaluator, CV analysis unavailable)
    - embedding_provider / chroma_persist_directory: semantic retrieval
    - use_semantic_retrieval: False skips the embedding model entirely
    """

    def __init__(
        self,
        *,
        llm_client_factory: Callable[[], LLMClient] | None = None,
        question_bank_path: Path | str = DEFAULT_QUESTION_BANK_PATH,
        embedding_provider: EmbeddingProvider | None = None,
        chroma_persist_directory: str | None = None,
        use_semantic_retrieval: bool | None = None,
        market_data_directory: Path | str = DEFAULT_MARKET_DIR,
        interview_db_path: Path | str | None = _FROM_SETTINGS,
        interview_auth_enabled: bool | None = None,
        interview_auth_key: str | None = None,
        interview_ownership_db_path: Path | str | None = None,
        candidate_admission_enabled: bool | None = None,
        candidate_admission_db_path: Path | str | None = None,
        cv_parser_backend: Literal["local", "isolated_experimental"] | None = None,
        voice_enabled: bool | None = None,
        speech_to_text_providers: Sequence[SpeechToText] | None = None,
        text_to_speech_providers: Sequence[TextToSpeech] | None = None,
        voice_cache_directory: Path | str | None = _FROM_SETTINGS,
        interview_database_url: str | None = None,
    ) -> None:
        if llm_client_factory is None and settings.GROQ_API_KEY.strip():
            llm_client_factory = _groq_client_factory
        self._llm_client_factory = llm_client_factory
        self._question_bank_path = Path(question_bank_path)
        self._embedding_provider = embedding_provider
        self._chroma_persist_directory = chroma_persist_directory
        # None: SEMANTIC_RETRIEVAL_ENABLED. Off skips the embedding model entirely
        # (e.g. a cloud demo without a built Chroma index).
        self._use_semantic_retrieval = (
            settings.SEMANTIC_RETRIEVAL_ENABLED
            if use_semantic_retrieval is None
            else use_semantic_retrieval
        )
        self._market_data_directory = Path(market_data_directory)
        # PostgreSQL for checkpoints and ownership when set (None: settings).
        self._interview_database_url = (
            settings.INTERVIEW_DATABASE_URL.get_secret_value()
            if interview_database_url is None
            else interview_database_url
        ).strip()
        # None or "" keeps interviews in memory (tests, demos).
        self._interview_db_path = (
            settings.INTERVIEW_DB_PATH if interview_db_path is _FROM_SETTINGS else interview_db_path
        )
        self.interview_auth_enabled = (
            settings.INTERVIEW_AUTH_ENABLED
            if interview_auth_enabled is None
            else interview_auth_enabled
        )
        self._interview_auth_key = (
            settings.INTERVIEW_AUTH_HMAC_KEY.get_secret_value()
            if interview_auth_key is None
            else interview_auth_key
        )
        self._interview_ownership_db_path = (
            settings.INTERVIEW_OWNERSHIP_DB_PATH
            if interview_ownership_db_path is None
            else interview_ownership_db_path
        )
        self.candidate_admission_enabled = (
            settings.CANDIDATE_ADMISSION_ENABLED
            if candidate_admission_enabled is None
            else candidate_admission_enabled
        )
        self._candidate_admission_db_path = (
            settings.CANDIDATE_ADMISSION_DB_PATH
            if candidate_admission_db_path is None
            else candidate_admission_db_path
        )
        self._cv_parser_backend = (
            settings.CV_PARSER_BACKEND
            if cv_parser_backend is None
            else cv_parser_backend
        )
        if self._cv_parser_backend not in {"local", "isolated_experimental"}:
            raise ValueError("Unsupported CV parser backend")
        if self._cv_parser_backend == "isolated_experimental" and (
            settings.ENV.strip().lower()
            not in {"development", "dev", "local", "test", "testing"}
        ):
            raise RuntimeError("Experimental CV parsing is development-only")
        self.voice_enabled = settings.VOICE_ENABLED if voice_enabled is None else voice_enabled
        self._stt_providers = speech_to_text_providers
        self._tts_providers = text_to_speech_providers
        self._voice_cache_directory = (
            settings.VOICE_CACHE_DIR if voice_cache_directory is _FROM_SETTINGS else voice_cache_directory
        )
        if self.candidate_admission_enabled and not self.interview_auth_enabled:
            raise RuntimeError("Candidate admission requires verified authentication")
        if self.candidate_admission_enabled and (
            not str(self._candidate_admission_db_path).strip()
            or str(self._candidate_admission_db_path) == ":memory:"
        ):
            raise RuntimeError("Candidate admission requires a file-backed database")
        if is_production_environment(settings.ENV) and not self.interview_auth_enabled:
            raise RuntimeError("Interview authentication is required in production")
        if self.interview_auth_enabled and len(self._interview_auth_key.encode()) < 32:
            raise RuntimeError("INTERVIEW_AUTH_HMAC_KEY must be at least 32 bytes")
        if (
            self.interview_auth_enabled
            and not self._interview_database_url
            and not str(self._interview_ownership_db_path).strip()
        ):
            raise RuntimeError("Interview ownership database path is required")

    def close(self) -> None:
        """Release database connections opened by this container."""
        graph = self.__dict__.get("interview_graph")
        if graph is not None:
            from src.infrastructure.persistence.interview_checkpointer import close_checkpointer

            close_checkpointer(graph._checkpointer)
        ownership = self.__dict__.get("interview_ownership")
        repository = getattr(ownership, "_repository", None)
        close = getattr(repository, "close", None)
        if callable(close):
            close()

    @cached_property
    def speech_to_text(self) -> SpeechToTextService:
        """Voice mode STT chain; empty when voice is off (nothing is loaded)."""
        if not self.voice_enabled:
            return SpeechToTextService(providers=())
        if self._stt_providers is not None:
            return SpeechToTextService(providers=tuple(self._stt_providers))
        from src.infrastructure.speech.factory import speech_to_text_providers

        return SpeechToTextService(providers=speech_to_text_providers(settings))

    @cached_property
    def question_speech(self) -> QuestionSpeechService:
        """Voice mode TTS chain for bank questions, with an on-disk cache."""
        providers: tuple[TextToSpeech, ...] = ()
        if self.voice_enabled:
            if self._tts_providers is not None:
                providers = tuple(self._tts_providers)
            else:
                from src.infrastructure.speech.factory import text_to_speech_providers

                providers = text_to_speech_providers(settings)
        cache = str(self._voice_cache_directory or "").strip()
        return QuestionSpeechService(
            providers=providers,
            question_repository=self.interview_session_service.question_repository,
            cache_directory=Path(cache) if cache else None,
        )

    @cached_property
    def candidate_admission(self):
        from src.application.security.candidate_admission import (
            CandidateAdmissionService,
        )
        from src.infrastructure.persistence.sqlite_candidate_admission_repository import (
            SQLiteCandidateAdmissionRepository,
        )

        return CandidateAdmissionService(
            SQLiteCandidateAdmissionRepository(self._candidate_admission_db_path)
        )

    @cached_property
    def interview_token_verifier(self):
        from src.infrastructure.security.interview_token_verifier import (
            HMACInterviewTokenVerifier,
        )

        return HMACInterviewTokenVerifier(
            signing_key=self._interview_auth_key,
            issuer=settings.INTERVIEW_AUTH_ISSUER,
            audience=settings.INTERVIEW_AUTH_AUDIENCE,
        )

    @cached_property
    def interview_ownership(self):
        from src.application.security.interview_ownership import (
            InterviewOwnershipService,
        )
        from src.infrastructure.persistence.sqlite_interview_ownership import (
            SQLiteInterviewOwnershipRepository,
        )

        if self._interview_database_url:
            from src.infrastructure.persistence.postgres_interview_ownership import (
                PostgresInterviewOwnershipRepository,
            )

            # Set up the checkpointer tables first. Every operation gate comes
            # from this store and holds a transaction open; the checkpointer's
            # setup runs CREATE INDEX CONCURRENTLY, which waits for all open
            # transactions, so it must never run inside a gate.
            _ = self.interview_graph

            return InterviewOwnershipService(
                PostgresInterviewOwnershipRepository(self._interview_database_url)
            )
        return InterviewOwnershipService(
            SQLiteInterviewOwnershipRepository(self._interview_ownership_db_path)
        )

    @cached_property
    def interview_deletion(self):
        from src.application.security.interview_deletion import InterviewDeletionService

        return InterviewDeletionService(
            owners=self.interview_ownership, checkpoints=self.interview_graph
        )

    @cached_property
    def market_weights(self) -> MarketWeightsProvider:
        return MarketWeightsProvider(MarketDataStore(self._market_data_directory))

    @property
    def has_llm(self) -> bool:
        return self._llm_client_factory is not None

    @cached_property
    def llm_client(self) -> LLMClient:
        if self._llm_client_factory is None:
            raise RuntimeError("No LLM configured; set GROQ_API_KEY.")
        return self._llm_client_factory()

    @cached_property
    def retrieval(self) -> RetrievalContainer:
        from src.infrastructure.containers.retrieval_container import RetrievalContainer

        kwargs: dict[str, object] = {"embedding_provider": self._embedding_provider}
        if self._chroma_persist_directory is not None:
            kwargs["persist_directory"] = self._chroma_persist_directory
        return RetrievalContainer(**kwargs)  # type: ignore[arg-type]

    @cached_property
    def evaluation(self) -> EvaluationContainer:
        from src.infrastructure.containers.evaluation_container import EvaluationContainer

        factory = (lambda: self.llm_client) if self.has_llm else None
        return EvaluationContainer(llm_client_factory=factory)

    @cached_property
    def cv(self) -> CVContainer:
        from src.infrastructure.containers.cv_container import CVContainer

        return CVContainer(
            llm_client=self.llm_client if self.has_llm else None,
            market_ranking=self.market_weights.ranked_categories,
            parser_backend=self._cv_parser_backend,
        )

    @cached_property
    def interview_session_service(self) -> InterviewSessionService:
        from src.application.services.interview_session_service import (
            InterviewSessionService,
        )
        from src.infrastructure.repositories.json_question_repository_builder import (
            JsonQuestionRepositoryBuilder,
        )
        from src.domain.scoring.question_priority_scorer import QuestionPriorityScorer

        retriever = None
        if self._use_semantic_retrieval:
            # Resolved on first use, so the embedding model loads lazily and
            # a load failure only disables retrieval (see the service).
            def retriever(*, query, context, top_k):  # type: ignore[no-untyped-def]
                return [
                    result.question
                    for result in self.question_retrieval_service.retrieve(
                        query=query, context=context, top_k=top_k
                    )
                ]

        return InterviewSessionService(
            question_repository=MarketWeightedQuestionRepository(
                base=JsonQuestionRepositoryBuilder.build_default(
                    file_path=self._question_bank_path,
                ),
                weights=self.market_weights,
            ),
            scoring_engine=QuestionPriorityScorer(),
            evaluator=self.evaluation.evaluator,
            retriever=retriever,
        )

    @cached_property
    def interview_graph(self) -> InterviewGraphRunner:
        """Interviews run on the LangGraph state machine (one thread each)."""
        from src.application.graph.interview_graph import InterviewGraphRunner
        from src.infrastructure.persistence.interview_checkpointer import (
            build_interview_checkpointer,
        )

        return InterviewGraphRunner(
            self.interview_session_service,
            checkpointer=build_interview_checkpointer(
                self._interview_db_path, database_url=self._interview_database_url
            ),
        )

    @property
    def answer_evaluation_service(self) -> AnswerEvaluationService:
        return self.evaluation.answer_evaluation_service

    @property
    def adaptive_selection_service(self) -> AdaptiveQuestionSelectionService:
        return self.retrieval.adaptive_selection_service

    @property
    def question_retrieval_service(self) -> SemanticQuestionRetrievalService:
        return self.retrieval.question_retrieval_service

    @property
    def cv_analysis_orchestration_service(self) -> CVAnalysisOrchestrationService:
        return self.cv.cv_analysis_orchestration_service
