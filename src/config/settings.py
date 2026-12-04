from typing import Literal

from pydantic import SecretStr

from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict,
)


class Settings(BaseSettings):
    """
    Merkezi application configuration modeli.

    Bu modelin amacı:
        Uygulamanın tüm runtime configuration bilgisini merkezi, type-safe ve
        validate edilmiş şekilde yönetmektir.

    Modern backend sistemlerinde configuration neden önemlidir?
        Çünkü production-grade uygulamalarda:
            - API key'ler
            - model isimleri
            - environment bilgileri
            - database path'leri
            - provider ayarları

        hard-coded tutulmamalıdır.

    Hard-coded configuration problemleri:
        ✘ environment değişimi zorlaşır
        ✘ secret yönetimi riskli olur
        ✘ deployment karmaşıklaşır
        ✘ test isolation zorlaşır
        ✘ CI/CD süreçleri kırılgan olur

    Settings modeli sayesinde:
        ✔ centralized configuration
        ✔ environment-based runtime behavior
        ✔ type-safe config access
        ✔ automatic validation
        ✔ cleaner deployment
        ✔ safer secret handling
        ✔ easier testing

    Neden BaseSettings kullanıyoruz?
        Çünkü pydantic-settings:
            - environment variable parsing
            - type conversion
            - validation
            - .env loading

        gibi kritik özellikleri otomatik sağlar.

    Örnek:
        ENV değişkeni:
            EMBEDDING_MODEL_NAME=all-MiniLM-L6-v2

        otomatik olarak:
            str

        tipine dönüştürülür.

    Mimari yaklaşım:
        Settings:
            application configuration boundary

        olarak düşünülmelidir.

    Mimari konum:
        Environment Variables / .env
                    ↓
              Pydantic Settings
                    ↓
                Application

    Bu model hangi alanları yönetiyor?
        ✔ application metadata
        ✔ environment configuration
        ✔ dataset path'leri
        ✔ vector database config
        ✔ embedding model config
        ✔ LLM provider config

    Önemli tasarım notu:
        Settings modeli:
            runtime configuration

        temsil eder.

        Şunları içermez:
            ✘ business logic
            ✘ orchestration
            ✘ provider SDK instance'ları
            ✘ runtime mutable state

    Environment-based architecture neden önemli?
        Çünkü aynı kod:
            - local development
            - staging
            - production
            - CI pipeline

        ortamlarında farklı config ile çalışmalıdır.

    Örnek:
        Development:
            local ChromaDB
            mock evaluator

        Production:
            cloud vector store
            real Groq/OpenAI provider

    Gelecekte eklenebilecek config alanları:
        - OPENAI_API_KEY
        - COHERE_API_KEY
        - LOG_LEVEL
        - TELEMETRY_ENABLED
        - CACHE_TTL
        - RETRY_COUNT
        - RATE_LIMIT
        - REDIS_URL
        - POSTGRES_URL

    Güvenlik notu:
        Secret değerler:
            source control içerisine yazılmamalıdır.

        Bunun yerine:
            .env
            environment variable
            secret manager

        kullanılmalıdır.

    Example:
        settings = Settings()

        print(settings.APP_NAME)

    Output:
        "InterviewForge"
    """

    # ---------------------------------------------------------
    # PYDANTIC SETTINGS CONFIG
    # ---------------------------------------------------------
    # Pydantic Settings'in nasıl davranacağını tanımlar.
    #
    # Bu inner class:
    #   - .env loading
    #   - environment parsing behavior
    #   - case sensitivity
    #   - encoding
    # gibi davranışları kontrol etmek için gereklidir.
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
    )

    # ---------------------------------------------------------
    # APPLICATION NAME
    # ---------------------------------------------------------
    # Uygulamanın resmi adıdır.
    #
    # Kullanım alanları:
    #   - logging
    #   - telemetry
    #   - API metadata
    #   - CLI headers
    #   - monitoring
    #
    # Örnek:
    #   "InterviewForge"
    #
    # Bu alan zorunludur.
    APP_NAME: str = "AI Engineer Interview Agent"

    # ---------------------------------------------------------
    # ENVIRONMENT NAME
    # ---------------------------------------------------------
    # Uygulamanın hangi environment'ta çalıştığını belirtir.
    #
    # Örnek:
    #   "development"
    #   "staging"
    #   "production"
    #   "test"
    #
    # Varsayılan:
    #   development
    #
    # Bu alan:
    #   - debug behavior
    #   - logging level
    #   - provider selection
    #   - telemetry
    #
    # gibi davranışları etkileyebilir.
    ENV: str = "development"

    # ---------------------------------------------------------
    # QUESTION DATASET PATH
    # ---------------------------------------------------------
    # Interview question dataset dosyasının path bilgisidir.
    #
    # Örnek:
    #   "data/questions.json"
    #
    # JsonQuestionRepository tarafından kullanılır.
    #
    # Bu alan zorunludur.
    QUESTION_DATA_PATH: str = "data/questions.json"

    # ---------------------------------------------------------
    # CHROMA PERSIST DIRECTORY
    # ---------------------------------------------------------
    # ChromaDB vector index verilerinin disk üzerinde tutulacağı dizindir.
    #
    # Örnek:
    #   "data/chroma"
    #
    # ChromaVectorStore tarafından kullanılır.
    CHROMA_PERSIST_DIR: str = "data/chroma"

    # ---------------------------------------------------------
    # INTERVIEW DATABASE
    # ---------------------------------------------------------
    # SQLite file holding interview state (LangGraph checkpoints), so
    # interviews survive API restarts and can be resumed. Contains candidate
    # answers: keep it out of version control and backups you share.
    # Empty string = in-memory only (interviews lost on restart).
    INTERVIEW_DB_PATH: str = "data/app/interviews.sqlite"
    # PostgreSQL instead of the SQLite files for interview checkpoints and
    # ownership, e.g. postgresql://user:pass@host/db?sslmode=require. Empty:
    # SQLite (INTERVIEW_DB_PATH, INTERVIEW_OWNERSHIP_DB_PATH). Needs the
    # optional packages in requirements-postgres.txt.
    INTERVIEW_DATABASE_URL: SecretStr = SecretStr("")

    # First-party, trusted-issuer interview bearer auth. For local demos only,
    # auth can be disabled. The production composition root refuses to start
    # without it. The key is supplied through a secret manager/environment.
    INTERVIEW_AUTH_ENABLED: bool = False
    INTERVIEW_AUTH_HMAC_KEY: SecretStr = SecretStr("")
    INTERVIEW_AUTH_ISSUER: str = "interview-agent-local"
    INTERVIEW_AUTH_AUDIENCE: str = "interview-api"
    INTERVIEW_OWNERSHIP_DB_PATH: str = "data/app/interview-owners.sqlite"
    INTERVIEW_RETENTION_DAYS: int = 30

    # Staging-only candidate API admission policy. Production candidate routes
    # remain denied until full owner authorization and isolated PDF processing.
    CANDIDATE_ADMISSION_ENABLED: bool = False
    CANDIDATE_ADMISSION_DB_PATH: str = "data/app/candidate-admission.sqlite"

    # Disabled by default; opt-in only with synthetic PDFs on local Linux.
    CV_PARSER_BACKEND: Literal["local", "isolated_experimental"] = "local"

    # Faz 5 voice interview (decisions 16-17). Off by default: the voice API
    # answers 404 and no speech package or model is loaded. Providers are
    # tried in order; unusable ones (missing key, package or model) are
    # skipped. Production keeps denying /voice/* (candidate-data surface).
    VOICE_ENABLED: bool = False
    STT_PROVIDERS: str = "faster_whisper,groq_whisper"
    TTS_PROVIDERS: str = "elevenlabs,piper"
    FASTER_WHISPER_MODEL: str = "base"
    GROQ_WHISPER_MODEL: str = "whisper-large-v3-turbo"
    ELEVENLABS_API_KEY: SecretStr = SecretStr("")
    # A professional, neutral interviewer voice (PROJECT_CONTEXT, Faz 5).
    ELEVENLABS_VOICE_ID: str = ""
    ELEVENLABS_MODEL: str = "eleven_multilingual_v2"
    PIPER_MODEL_PATH: str = ""
    # Synthesized bank questions (not candidate data); safe to delete.
    VOICE_CACHE_DIR: str = "data/app/voice-cache"

    # Where the Streamlit UI finds the API (read by src/ui/constants/api_routes.py
    # from the environment). Declared here so a `.env` holding it is valid.
    INTERVIEW_API_URL: str = "http://127.0.0.1:8000"


    # Trusted Streamlit-server bridge from native st.login/st.user OIDC to
    # the first-party interview API bearer token. These identifiers must
    # match the configured and verified provider; no default identity exists.
    INTERVIEW_UI_OIDC_ISSUER: str = ""
    INTERVIEW_UI_OIDC_CLIENT_ID: str = ""
    INTERVIEW_UI_TENANT_ID: str = ""



    # ---------------------------------------------------------
    # CHROMA COLLECTION NAME
    # ---------------------------------------------------------
    # ChromaDB collection adı.
    #
    # Collection:
    #   semantic vector namespace gibi düşünülebilir.
    #
    # Örnek:
    #   "questions"
    #
    # Farklı retrieval dataset'leri için farklı collection'lar kullanılabilir.
    CHROMA_COLLECTION_NAME: str = "questions"

    # Semantic question retrieval (embeddings + Chroma). Off: questions are
    # chosen by the rules and the priority formula only, and the embedding
    # model is never loaded (smaller, faster cloud instances).
    SEMANTIC_RETRIEVAL_ENABLED: bool = True

    # ---------------------------------------------------------
    # EMBEDDING MODEL NAME
    # ---------------------------------------------------------
    # Kullanılacak embedding model identifier bilgisidir.
    #
    # Örnek:
    #   "all-MiniLM-L6-v2"
    #   "BAAI/bge-small-en"
    #
    # SentenceTransformerEmbeddingModel tarafından kullanılır.
    #
    # Bu config sayesinde:
    #   embedding backend değiştirmek kolaylaşır.
    EMBEDDING_MODEL_NAME: str = "all-MiniLM-L6-v2"

    # ---------------------------------------------------------
    # GROQ API KEY
    # ---------------------------------------------------------
    # Groq provider authentication secret bilgisidir.
    #
    # Varsayılan:
    #   ""
    #
    # Production ortamında environment variable üzerinden verilmelidir.
    #
    # Güvenlik notu:
    #   API key source control'e yazılmamalıdır.
    #
    # Kullanım alanları:
    #   - Groq evaluator
    #   - LLM inference
    #   - interview evaluation
    GROQ_API_KEY: str = ""

    # ---------------------------------------------------------
    # GROQ MODEL NAME
    # ---------------------------------------------------------
    # Kullanılacak Groq model identifier bilgisidir.
    #
    # Örnek:
    #   "llama3-70b-8192"
    #   "mixtral-8x7b-32768"
    #
    # Bu config sayesinde:
    #   model switching centralized hale gelir.
    GROQ_MODEL_NAME: str = "llama-3.3-70b-versatile"


# ---------------------------------------------------------
# GLOBAL SETTINGS INSTANCE
# ---------------------------------------------------------
# Uygulama genelinde kullanılacak merkezi Settings instance'ı oluşturulur.
#
# Böylece:
#   from src.config.settings import settings
#
# şeklinde centralized config access sağlanır.
#
# Bu instance:
#   import sırasında environment variable'ları parse eder.
settings = Settings()
