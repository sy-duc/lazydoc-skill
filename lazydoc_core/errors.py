"""Thông báo lỗi thân thiện dùng chung cho các thao tác với file.

Port từ tool LazyDoc cũ (src/core/error_messages.py).
"""

import errno

FILE_ACCESS_ERROR_MESSAGE = (
    "File đang được mở hoặc bị ứng dụng khác khóa. "
    "Vui lòng đóng file rồi thử lại."
)

# Mã lỗi Windows: 5 = access denied, 32 = sharing violation, 33 = lock violation
_WINDOWS_ACCESS_ERRORS = {5, 32, 33}


def format_file_error(error: Exception) -> str:
    """Chuyển lỗi truy cập file thường gặp thành thông báo dễ hiểu.

    Args:
        error: Exception gốc.

    Returns:
        Thông báo thân thiện nếu là lỗi file bị khóa/không có quyền, ngược lại giữ nguyên.
    """
    winerror = getattr(error, "winerror", None)
    if (
        isinstance(error, PermissionError)
        or getattr(error, "errno", None) in {errno.EACCES, errno.EPERM}
        or winerror in _WINDOWS_ACCESS_ERRORS
    ):
        return FILE_ACCESS_ERROR_MESSAGE
    return str(error)
