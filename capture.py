"""Windows Graphics Capture, bound to an HWND. Never falls back to the desktop."""
import ctypes as ct
from datetime import timedelta
import time
from uuid import UUID

import numpy as np
from winrt.windows.graphics.capture import Direct3D11CaptureFramePool
from winrt.windows.graphics.capture.interop import create_for_window
from winrt.windows.graphics.directx import DirectXPixelFormat
from winrt.windows.graphics.directx.direct3d11.interop import create_direct3d11_device_from_dxgi_device
from winrt.windows.graphics.imaging import SoftwareBitmap
from winrt.windows.storage.streams import Buffer


INTERVAL = 3.0
FORMAT = DirectXPixelFormat.B8_G8_R8_A8_UINT_NORMALIZED


def _make_device():
    """Wrap D3D11CreateDevice's IDXGIDevice in a WinRT IDirect3DDevice."""
    ptr = ct.c_void_p
    make = ct.WinDLL("d3d11").D3D11CreateDevice
    make.restype = ct.HRESULT
    make.argtypes = [ptr, ct.c_uint, ptr, ct.c_uint, ptr, ct.c_uint, ct.c_uint,
                     ct.POINTER(ptr), ptr, ptr]
    device, dxgi = ptr(), ptr()
    # D3D_DRIVER_TYPE_HARDWARE, D3D11_CREATE_DEVICE_BGRA_SUPPORT, D3D11_SDK_VERSION
    make(None, 1, None, 0x20, None, 0, 7, ct.byref(device), None, None)
    query = ct.WINFUNCTYPE(ct.HRESULT, ptr, ptr, ct.POINTER(ptr))
    release = ct.WINFUNCTYPE(ct.c_ulong, ptr)

    def method(obj, index):
        return ct.cast(obj, ct.POINTER(ct.POINTER(ptr)))[0][index]

    try:
        iid = UUID("54ec77fa-1377-44e6-8c32-88fd5f44c84c").bytes_le
        query(method(device, 0))(device, iid, ct.byref(dxgi))
        return create_direct3d11_device_from_dxgi_device(dxgi.value)
    finally:
        if dxgi:
            release(method(dxgi, 2))(dxgi)
        release(method(device, 2))(device)


class WindowCapture:
    def __init__(self, hwnd, interval=INTERVAL):
        self.hwnd = hwnd
        self.device = self.pool = self.session = None
        try:
            self.item = create_for_window(hwnd)
            self.size = self.item.size
            self.device = _make_device()
            self.pool = Direct3D11CaptureFramePool.create_free_threaded(
                self.device, FORMAT, 2, self.size)
            self.session = self.pool.create_capture_session(self.item)
            try:
                self.session.is_cursor_capture_enabled = False
            except (AttributeError, OSError):
                pass  # Older Windows builds do not expose this property.
            try:
                self.session.min_update_interval = timedelta(seconds=interval)
            except (AttributeError, OSError, OverflowError, ValueError):
                pass  # CPU readback and recognition are still rate-limited.
            self.session.start_capture()
        except Exception:
            self.close()
            raise

    def close(self):
        for name in ("session", "pool", "device"):
            obj = getattr(self, name)
            if obj is not None:
                setattr(self, name, None)
                try:
                    obj.close()
                except OSError:
                    pass
        self.item = None

    def _next_frame(self):
        frame = self.pool.try_get_next_frame()
        if frame is None:
            return None
        # Prefer the newest surface, even if the OS ignored MinUpdateInterval.
        newer = self.pool.try_get_next_frame()
        if newer is not None:
            frame.close()
            frame = newer
        return frame

    def read(self, timeout=1.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            frame = self._next_frame()
            if frame is None:
                time.sleep(.025)
                continue
            size = frame.content_size
            if (size.width, size.height) != (self.size.width, self.size.height):
                frame.close()
                if min(size.width, size.height) <= 0:
                    return None
                self.pool.recreate(self.device, FORMAT, 2, size)
                self.size = size
                continue
            try:
                bitmap = SoftwareBitmap.create_copy_from_surface_async(frame.surface).get()
                try:
                    buf = Buffer(size.width * size.height * 4)
                    bitmap.copy_to_buffer(buf)
                    return np.frombuffer(buf, np.uint8).reshape(size.height, size.width, 4)
                finally:
                    bitmap.close()
            finally:
                frame.close()
        return None
