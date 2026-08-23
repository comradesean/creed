package zlibexact

import (
	"encoding/binary"
	"fmt"
	"io"
	"sync"
)

var modulePool = sync.Pool{
	New: func() any {
		return New()
	},
}

// getModule retrieves a module from the pool and resets its initial state.
func getModule() *Module {
	m := modulePool.Get().(*Module)
	// Restore global data area (zlib's tables, etc.)
	memory_init(m.memory, data0, uint32(i32(1024)), 0, len(data0))
	// Reset stack pointer to the initial state defined in New()
	m.___stack_pointer = i32(78160)
	return m
}

func putModule(m *Module) {
	modulePool.Put(m)
}

// z_stream is 56 bytes in the wasm (32-bit) build this package is transpiled
// from; every stream below is allocated at that size. The wrappers drive it
// through four of its fields, at these offsets.
const (
	zStreamSize = 56

	offNextIn   = 0  // next_in: pointer to the bytes still to consume
	offAvailIn  = 4  // avail_in: how many of them there are
	offNextOut  = 12 // next_out: pointer to the output buffer
	offAvailOut = 16 // avail_out: how much room it has left
)

// zlibVersion is the version string deflateInit2_ and inflateInit2_ check the
// caller against, NUL-terminated as C expects.
const zlibVersion = "1.3.2.1\x00"

// newStream allocates a zeroed z_stream and the version string the init
// functions insist on, then runs init -- a closure over XdeflateInit2_ or
// XinflateInit2_ -- against them. On failure nothing is left allocated; on
// success the caller owns strmPtr and must Xfree it after the matching
// XdeflateEnd/XinflateEnd. op names the init call for the error message.
func newStream(m *Module, op string, init func(strmPtr, verPtr int32) int32) (int32, error) {
	strmPtr := m.Xmalloc(zStreamSize)
	if strmPtr == 0 {
		return 0, fmt.Errorf("zlib: allocation failed")
	}
	for i := int32(0); i < zStreamSize; i++ {
		m.memory[strmPtr+i] = 0
	}

	verPtr := m.Xmalloc(int32(len(zlibVersion)))
	if verPtr == 0 {
		m.Xfree(strmPtr)
		return 0, fmt.Errorf("zlib: allocation failed")
	}
	copy(m.memory[verPtr:], zlibVersion)
	defer m.Xfree(verPtr)

	if ret := init(strmPtr, verPtr); ret != 0 {
		m.Xfree(strmPtr)
		return 0, fmt.Errorf("zlib: %s failed with code %d", op, ret)
	}
	return strmPtr, nil
}

// Compress compresses data exactly as C zlib's compress2(dst, dstLen, src,
// srcLen, level) does, for level -1 (default) or 0..9. The output is
// byte-identical to the C library's, which is the whole point of this package.
//
// It mirrors compress2's implementation: deflateInit2_ with the default window
// and memory settings, then a single deflate(Z_FINISH) over the whole input.
func Compress(data []byte, level int) ([]byte, error) {
	if level < -1 || level > 9 {
		return nil, fmt.Errorf("zlib: invalid compression level %d", level)
	}
	m := getModule()
	defer putModule(m)
	sourceLen := int32(len(data))
	bound := _compressBound(sourceLen)

	srcPtr := m.Xmalloc(sourceLen)
	destPtr := m.Xmalloc(bound)
	if (sourceLen > 0 && srcPtr == 0) || destPtr == 0 {
		return nil, fmt.Errorf("zlib: allocation failed")
	}
	defer m.Xfree(srcPtr)
	defer m.Xfree(destPtr)

	// deflateInit2_(strm, level, Z_DEFLATED, MAX_WBITS, DEF_MEM_LEVEL, Z_DEFAULT_STRATEGY)
	strmPtr, err := newStream(m, "deflateInit2", func(s, v int32) int32 {
		return m.XdeflateInit2_(s, int32(level), 8, 15, 8, 0, v, zStreamSize)
	})
	if err != nil {
		return nil, err
	}
	defer m.Xfree(strmPtr)
	defer m.XdeflateEnd(strmPtr)

	copy(m.memory[srcPtr:], data)
	binary.LittleEndian.PutUint32(m.memory[strmPtr+offNextIn:], uint32(srcPtr))
	binary.LittleEndian.PutUint32(m.memory[strmPtr+offAvailIn:], uint32(sourceLen))
	binary.LittleEndian.PutUint32(m.memory[strmPtr+offNextOut:], uint32(destPtr))
	binary.LittleEndian.PutUint32(m.memory[strmPtr+offAvailOut:], uint32(bound))

	// Z_FINISH in one shot; the bound guarantees Z_STREAM_END.
	if ret := m.Xdeflate(strmPtr, 4); ret != 1 {
		return nil, fmt.Errorf("zlib: compression failed with code %d", ret)
	}

	actualSize := bound - int32(binary.LittleEndian.Uint32(m.memory[strmPtr+offAvailOut:]))
	result := make([]byte, actualSize)
	copy(result, m.memory[destPtr:destPtr+actualSize])
	return result, nil
}

// Decompress decompresses a zlib-compressed buffer.
func Decompress(data []byte) ([]byte, error) {
	m := getModule()
	defer putModule(m)
	sourceLen := int32(len(data))
	destLen := sourceLen * 4
	if destLen < 1024 {
		destLen = 1024
	}

	srcPtr := m.Xmalloc(sourceLen)
	destLenPtr := m.Xmalloc(4)
	if srcPtr == 0 || destLenPtr == 0 {
		return nil, fmt.Errorf("zlib: allocation failed")
	}
	defer m.Xfree(srcPtr)
	defer m.Xfree(destLenPtr)

	copy(m.memory[srcPtr:], data)

	for {
		destPtr := m.Xmalloc(destLen)
		if destPtr == 0 {
			return nil, fmt.Errorf("zlib: allocation failed")
		}
		binary.LittleEndian.PutUint32(m.memory[destLenPtr:], uint32(destLen))

		ret := m.Xuncompress(destPtr, destLenPtr, srcPtr, sourceLen)
		if ret == -5 { // Z_BUF_ERROR: destination buffer is too small
			m.Xfree(destPtr)
			destLen *= 2
			continue
		}

		if ret != 0 {
			m.Xfree(destPtr)
			return nil, fmt.Errorf("zlib: decompression failed with code %d", ret)
		}

		actualSize := binary.LittleEndian.Uint32(m.memory[destLenPtr:])
		result := make([]byte, actualSize)
		copy(result, m.memory[destPtr:destPtr+int32(actualSize)])
		m.Xfree(destPtr)
		return result, nil
	}
}

// Writer implements an io.WriteCloser that compresses data to an underlying io.Writer.
type Writer struct {
	m         *Module
	w         io.Writer
	strmPtr   int32
	inBufPtr  int32
	outBufPtr int32
	bufSize   int32
	closed    bool
}

// NewWriterLevel returns a Writer that compresses to w exactly as a C program
// calling deflateInit2_ with the default window and memory settings and feeding
// deflate() in chunks would. For levels 1 through 9 the stream is byte-identical
// to one-shot Compress; level 0 differs by chunking, as the package comment
// explains. The Writer holds module resources until Close.
func NewWriterLevel(w io.Writer, level int) (*Writer, error) {
	m := getModule()
	strmPtr, err := newStream(m, "deflateInit2", func(s, v int32) int32 {
		return m.XdeflateInit2_(s, int32(level), 8, 15, 8, 0, v, zStreamSize)
	})
	if err != nil {
		putModule(m)
		return nil, err
	}

	bs := int32(16384)
	return &Writer{m: m, w: w, strmPtr: strmPtr, inBufPtr: m.Xmalloc(bs), outBufPtr: m.Xmalloc(bs), bufSize: bs}, nil
}

func (w *Writer) Write(p []byte) (int, error) {
	if w.closed {
		return 0, io.ErrClosedPipe
	}
	off := 0
	for off < len(p) {
		chunk := int32(len(p) - off)
		if chunk > w.bufSize {
			chunk = w.bufSize
		}
		copy(w.m.memory[w.inBufPtr:], p[off:off+int(chunk)])
		binary.LittleEndian.PutUint32(w.m.memory[w.strmPtr+offNextIn:], uint32(w.inBufPtr))
		binary.LittleEndian.PutUint32(w.m.memory[w.strmPtr+offAvailIn:], uint32(chunk))
		for {
			binary.LittleEndian.PutUint32(w.m.memory[w.strmPtr+offNextOut:], uint32(w.outBufPtr))
			binary.LittleEndian.PutUint32(w.m.memory[w.strmPtr+offAvailOut:], uint32(w.bufSize))
			if ret := w.m.Xdeflate(w.strmPtr, 0); ret != 0 {
				return off, fmt.Errorf("zlib: deflate failed with code %d", ret)
			}
			written := w.bufSize - int32(binary.LittleEndian.Uint32(w.m.memory[w.strmPtr+offAvailOut:]))
			if written > 0 {
				w.w.Write(w.m.memory[w.outBufPtr : w.outBufPtr+written])
			}
			if binary.LittleEndian.Uint32(w.m.memory[w.strmPtr+offAvailOut:]) > 0 {
				break
			}
		}
		off += int(chunk)
	}
	return off, nil
}

func (w *Writer) Close() error {
	if w.closed {
		return nil
	}
	w.closed = true
	for {
		binary.LittleEndian.PutUint32(w.m.memory[w.strmPtr+offNextOut:], uint32(w.outBufPtr))
		binary.LittleEndian.PutUint32(w.m.memory[w.strmPtr+offAvailOut:], uint32(w.bufSize))
		ret := w.m.Xdeflate(w.strmPtr, 4)
		written := w.bufSize - int32(binary.LittleEndian.Uint32(w.m.memory[w.strmPtr+offAvailOut:]))
		if written > 0 {
			w.w.Write(w.m.memory[w.outBufPtr : w.outBufPtr+written])
		}
		if ret == 1 {
			break
		}
	}
	w.m.XdeflateEnd(w.strmPtr)
	w.m.Xfree(w.strmPtr)
	w.m.Xfree(w.inBufPtr)
	w.m.Xfree(w.outBufPtr)
	putModule(w.m)
	return nil
}

// Reader implements an io.ReadCloser that decompresses data from an underlying io.Reader.
type Reader struct {
	m                                     *Module
	r                                     io.Reader
	strmPtr, inBufPtr, outBufPtr, bufSize int32
	inBuf                                 []byte
	eof, closed                           bool
}

// NewReader returns a Reader that inflates the zlib stream in r through the
// same transpiled C inflate the rest of the package uses. The Reader holds
// module resources until Close.
func NewReader(r io.Reader) (*Reader, error) {
	m := getModule()
	strmPtr, err := newStream(m, "inflateInit2", func(s, v int32) int32 {
		return m.XinflateInit2_(s, 15, v, zStreamSize)
	})
	if err != nil {
		putModule(m)
		return nil, err
	}
	bs := int32(16384)
	return &Reader{m: m, r: r, strmPtr: strmPtr, inBufPtr: m.Xmalloc(bs), outBufPtr: m.Xmalloc(bs), bufSize: bs, inBuf: make([]byte, bs)}, nil
}

func (rd *Reader) Read(p []byte) (int, error) {
	if rd.closed {
		return 0, io.ErrClosedPipe
	}
	total := 0
	for total < len(p) {
		availIn := binary.LittleEndian.Uint32(rd.m.memory[rd.strmPtr+offAvailIn:])
		if availIn == 0 && !rd.eof {
			n, err := rd.r.Read(rd.inBuf)
			if n > 0 {
				copy(rd.m.memory[rd.inBufPtr:], rd.inBuf[:n])
				binary.LittleEndian.PutUint32(rd.m.memory[rd.strmPtr+offNextIn:], uint32(rd.inBufPtr))
				binary.LittleEndian.PutUint32(rd.m.memory[rd.strmPtr+offAvailIn:], uint32(n))
			}
			if err != nil {
				if err == io.EOF {
					rd.eof = true
				} else {
					return total, err
				}
			}
		}
		if binary.LittleEndian.Uint32(rd.m.memory[rd.strmPtr+offAvailIn:]) == 0 && rd.eof {
			return total, io.EOF
		}

		destL := int32(len(p) - total)
		if destL > rd.bufSize {
			destL = rd.bufSize
		}
		binary.LittleEndian.PutUint32(rd.m.memory[rd.strmPtr+offNextOut:], uint32(rd.outBufPtr))
		binary.LittleEndian.PutUint32(rd.m.memory[rd.strmPtr+offAvailOut:], uint32(destL))

		ret := rd.m.Xinflate(rd.strmPtr, 0)
		written := destL - int32(binary.LittleEndian.Uint32(rd.m.memory[rd.strmPtr+offAvailOut:]))
		if written > 0 {
			copy(p[total:], rd.m.memory[rd.outBufPtr:rd.outBufPtr+written])
			total += int(written)
		}
		if ret == 1 {
			rd.eof = true
			return total, nil
		}
		if ret != 0 {
			return total, fmt.Errorf("zlib: inflate failed with code %d", ret)
		}
		if written == 0 {
			break
		}
	}
	return total, nil
}

func (rd *Reader) Close() error {
	if !rd.closed {
		rd.closed = true
		rd.m.XinflateEnd(rd.strmPtr)
		rd.m.Xfree(rd.strmPtr)
		rd.m.Xfree(rd.inBufPtr)
		rd.m.Xfree(rd.outBufPtr)
		putModule(rd.m)
	}
	return nil
}
