"""Parser for TI CCS step-response text exports."""

from __future__ import annotations

import math
import re
from pathlib import Path

from core.errors import ErrorCode, OptiScopeError
from core.models import ParsedStepData, StepParseConfig
from core.parsers.base import BaseParser
from core.registry import register_parser

_HEX_FIELD = re.compile(r"^[0-9A-Fa-f]+$")


@register_parser("ti_step_dat")
class TiStepDatParser(BaseParser):
    name = "ti_step_dat"
    extensions = (".dat", ".txt")

    def parse(
        self, file_path: str, config: StepParseConfig, series_id: str
    ) -> ParsedStepData:
        path = Path(file_path)
        if not path.is_file():
            raise OptiScopeError(
                ErrorCode.ERR_FILE_NOT_FOUND,
                f"Input file does not exist or is not readable: {file_path}",
                {"file_path": file_path},
            )
        if path.suffix.lower() not in self.extensions:
            raise OptiScopeError(
                ErrorCode.ERR_UNSUPPORTED_FORMAT,
                f"Unsupported step-data extension: {path.suffix}",
                {"file_path": str(path), "extension": path.suffix.lower()},
            )
        if config.channel_order not in ("ref_then_fdk", "fdk_then_ref"):
            raise OptiScopeError(
                ErrorCode.ERR_INVALID_CHANNEL_ORDER,
                f"Invalid channel order: {config.channel_order}",
                {"channel_order": config.channel_order},
            )

        try:
            lines = path.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeError) as exc:
            raise OptiScopeError(
                ErrorCode.ERR_FILE_NOT_FOUND,
                f"Input file does not exist or is not readable: {file_path}",
                {"file_path": file_path, "reason": str(exc)},
            ) from exc
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines:
            raise OptiScopeError(
                ErrorCode.ERR_FILE_EMPTY,
                f"Input file is empty: {file_path}",
                {"file_path": file_path},
            )

        header_raw: str | None = None
        header_declared_samples: int | None = None
        warnings: list[str] = []
        first_data_line = 0
        if config.skip_header:
            header_raw = lines[0]
            first_data_line = 1
            fields = header_raw.split()
            if len(fields) == 6 and all(_HEX_FIELD.fullmatch(field) for field in fields):
                header_declared_samples = int(fields[4], 16)

        raw_values = lines[first_data_line:]
        if not raw_values:
            raise OptiScopeError(
                ErrorCode.ERR_FILE_EMPTY,
                "No effective data remains after skipping the header",
                {"file_path": str(path), "skip_header": config.skip_header},
            )

        values: list[float] = []
        for offset, raw in enumerate(raw_values, start=first_data_line + 1):
            text = raw.strip()
            try:
                value = float(text)
            except ValueError as exc:
                raise OptiScopeError(
                    ErrorCode.ERR_INVALID_NUMERIC,
                    f"Invalid numeric value on line {offset}: {raw!r}",
                    {"file_path": str(path), "line": offset, "value": raw},
                ) from exc
            if not math.isfinite(value):
                raise OptiScopeError(
                    ErrorCode.ERR_INVALID_NUMERIC,
                    f"Non-finite numeric value on line {offset}: {raw!r}",
                    {"file_path": str(path), "line": offset, "value": raw},
                )
            values.append(value)

        available_count = len(values)
        if header_declared_samples is not None and header_declared_samples != available_count:
            warnings.append(
                "TI header declares "
                f"{header_declared_samples} samples, but the file contains {available_count} "
                "effective data lines"
            )

        selected_count = config.total_samples
        if selected_count is not None:
            if (
                isinstance(selected_count, bool)
                or not isinstance(selected_count, int)
                or selected_count <= 0
                or selected_count % 2 != 0
                or selected_count > available_count
            ):
                raise OptiScopeError(
                    ErrorCode.ERR_SAMPLE_COUNT_MISMATCH,
                    "total_samples must be a positive even integer no greater than the "
                    "number of effective data lines",
                    {
                        "file_path": str(path),
                        "total_samples": selected_count,
                        "effective_lines": available_count,
                    },
                )
            values = values[:selected_count]
        else:
            selected_count = available_count
            if selected_count % 2 != 0:
                raise OptiScopeError(
                    ErrorCode.ERR_ODD_SAMPLE_COUNT,
                    "Effective sample count must be even when total_samples is not specified",
                    {"file_path": str(path), "effective_lines": selected_count},
                )

        per_channel = selected_count // 2
        first = values[:per_channel]
        second = values[per_channel:selected_count]
        if config.channel_order == "ref_then_fdk":
            ref, fdk = first, second
        else:
            fdk, ref = first, second

        return ParsedStepData(
            series_id=series_id,
            file_path=str(path),
            default_name=path.stem,
            header_raw=header_raw,
            header_declared_samples=header_declared_samples,
            sample_count_total=selected_count,
            sample_count_per_channel=per_channel,
            x_axis=[float(index) for index in range(per_channel)],
            ref=ref,
            fdk=fdk,
            warnings=warnings,
        )
