from __future__ import annotations

from src.api.security.candidate_identity import get_candidate_identity

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool

from src.api.dependencies.cv_dependencies import (
    get_cv_analysis_orchestration_service,
)
from src.api.mappers.cv_analysis_response_mapper import (
    CVAnalysisResponseMapper,
)
from src.api.schemas.cv_analysis_response import (
    CVAnalysisResponse,
)
from src.api.storage.cv_upload_file_storage import (
    CVUploadStorage,
    CVUploadTooLargeError,
)
from src.application.services.cv_analysis_orchestration_service import (
    CVAnalysisOrchestrationService,
)
from src.infrastructure.cv.pdfplumber_cv_text_extractor import (
    CVResourceLimitError,
)

router = APIRouter(
    prefix="/cv",
    tags=["CV Analysis"],
    dependencies=[Depends(get_candidate_identity)],
)


@router.post(
    "/analyze",
    response_model=CVAnalysisResponse,
    summary="Analyze candidate CV",
)
async def analyze_cv(
    file: UploadFile = File(...),
    service: CVAnalysisOrchestrationService = Depends(
        get_cv_analysis_orchestration_service,
    ),
) -> CVAnalysisResponse:
    """
    Extract a candidate profile from a PDF CV and compare it with the
    interview categories. The uploaded file is deleted after analysis.
    """
    try:
        content = await CVUploadStorage.read_limited(file)
    except CVUploadTooLargeError as exc:
        raise HTTPException(413, str(exc)) from exc

    try:
        with CVUploadStorage.temporary_pdf(content) as path:
            # PDF parsing and the LLM call block; keep the event loop free.
            profile, gap_analysis = await run_in_threadpool(
                service.analyze_cv,
                file_path=path,
            )
    except CVResourceLimitError as exc:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - malformed PDFs raise many types
        raise HTTPException(
            422,  # unprocessable content
            "Could not read text from this PDF.",
        ) from exc

    return CVAnalysisResponseMapper.from_profile_and_gap_analysis(
        profile=profile,
        gap_analysis=gap_analysis,
    )
