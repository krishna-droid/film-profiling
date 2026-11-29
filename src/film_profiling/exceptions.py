class ProfilingError(Exception):
    """Safe diagnostic for callers and CLI users."""

    exit_code = 1


class ConfigurationError(ProfilingError):
    exit_code = 2


class InvalidURL(ConfigurationError):
    pass


class DownloadError(ProfilingError):
    exit_code = 3


class DownloadTimeout(DownloadError):
    pass


class MediaError(ProfilingError):
    exit_code = 4


class MissingTool(MediaError):
    pass


class MissingAudio(MediaError):
    pass


class TranscriptionError(ProfilingError):
    exit_code = 5


class AuthenticationError(TranscriptionError):
    pass


class RateLimitError(TranscriptionError):
    pass


class InvalidResponse(TranscriptionError):
    pass


class TranscriptionTimeout(TranscriptionError):
    pass


class OutputError(ProfilingError):
    exit_code = 6


class DuplicateOutput(OutputError):
    pass
