"""Use Python's Unicode file handling for FreeType on Windows."""

import freetype


class WindowsFontFace(freetype.Face):
    def __init__(self, path_or_stream, index=0):
        if isinstance(path_or_stream, str) and not path_or_stream.isascii():
            with open(path_or_stream, "rb") as stream:
                super().__init__(stream, index)
        else:
            super().__init__(path_or_stream, index)


freetype.Face = WindowsFontFace
