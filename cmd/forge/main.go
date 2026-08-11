// Command forge lists and extracts entries from Scimitar .forge archives.
//
//	forge list   <archive>...          index, offset and name of every entry
//	forge names  <archive>...          just the names, one per line
//	forge block  <archive> <index> <out>  write one entry's raw block
//	forge scan   <archive>...          look for settings-archive directories
//
// The scan subcommand slides a settings-archive (.cxb) directory test over the
// raw bytes of each file. It only sees data that is stored uncompressed, but
// it costs one pass and needs no knowledge of the payload format.
package main

import (
	"bufio"
	"fmt"
	"io"
	"os"
	"strconv"

	"github.com/comradesean/acb-server/internal/forge"
)

func main() {
	if len(os.Args) < 3 {
		fmt.Fprintln(os.Stderr, "usage: forge list|names|scan <archive>... | forge block <archive> <index> <out>")
		os.Exit(2)
	}
	cmd, args := os.Args[1], os.Args[2:]

	var err error
	switch cmd {
	case "list":
		err = list(args, true)
	case "names":
		err = list(args, false)
	case "block":
		err = block(args)
	case "scan":
		err = scan(args)
	default:
		err = fmt.Errorf("unknown command %q", cmd)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "forge:", err)
		os.Exit(1)
	}
}

func list(paths []string, verbose bool) error {
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()

	for _, p := range paths {
		a, err := forge.Open(p)
		if err != nil {
			return err
		}
		if err := a.ReadNames(); err != nil {
			a.Close()
			return err
		}
		if verbose {
			fmt.Fprintf(out, "%s: version %d, %d entries, %d bytes\n", p, a.Version, len(a.Entries), a.Size())
		}
		for i, e := range a.Entries {
			if verbose {
				fmt.Fprintf(out, "  %5d  %#012x  key %08x  %8d bytes  %s\n", i, e.Offset, e.Key, e.Size, e.Name)
			} else {
				fmt.Fprintln(out, e.Name)
			}
		}
		a.Close()
	}
	return nil
}

func block(args []string) error {
	if len(args) != 3 {
		return fmt.Errorf("usage: forge block <archive> <index> <out>")
	}
	i, err := strconv.Atoi(args[1])
	if err != nil {
		return fmt.Errorf("bad index %q", args[1])
	}
	a, err := forge.Open(args[0])
	if err != nil {
		return err
	}
	defer a.Close()

	b, err := a.Block(i)
	if err != nil {
		return err
	}
	return os.WriteFile(args[2], b, 0o644)
}

// scan reports any place in a file that looks like a settings-archive
// directory: at least four consecutive 40-byte records whose first 32 bytes
// are a NUL-padded printable name and whose last 8 are a NUL-padded decimal.
func scan(paths []string) error {
	const (
		nameLen  = 32
		sizeLen  = 8
		entryLen = nameLen + sizeLen
		minRun   = 4
		window   = 1 << 22
	)

	looksLikeEntry := func(b []byte) bool {
		name := b[:nameLen]
		if name[0] < 'A' || name[0] > 'z' {
			return false
		}
		i := 0
		for i < nameLen && name[i] != 0 {
			if name[i] < 0x20 || name[i] > 0x7e {
				return false
			}
			i++
		}
		if i == 0 || i == nameLen {
			return false
		}
		for ; i < nameLen; i++ {
			if name[i] != 0 {
				return false
			}
		}
		size := b[nameLen:entryLen]
		j := 0
		for j < sizeLen && size[j] != 0 {
			if size[j] < '0' || size[j] > '9' {
				return false
			}
			j++
		}
		if j == 0 {
			return false
		}
		for ; j < sizeLen; j++ {
			if size[j] != 0 {
				return false
			}
		}
		return true
	}

	for _, p := range paths {
		f, err := os.Open(p)
		if err != nil {
			return err
		}
		buf := make([]byte, window+minRun*entryLen)
		var base int64
		carry := 0
		hits := 0
		for {
			n, err := io.ReadFull(f, buf[carry:])
			n += carry
			if n < minRun*entryLen {
				break
			}
			for i := 0; i+minRun*entryLen <= n; i++ {
				ok := true
				for k := 0; k < minRun; k++ {
					if !looksLikeEntry(buf[i+k*entryLen:]) {
						ok = false
						break
					}
				}
				if ok {
					hits++
					fmt.Printf("%s: %#x looks like a settings directory\n", p, base+int64(i))
				}
			}
			if err != nil {
				break
			}
			keep := minRun * entryLen
			copy(buf, buf[n-keep:n])
			base += int64(n - keep)
			carry = keep
		}
		f.Close()
		if hits == 0 {
			fmt.Printf("%s: nothing settings-archive shaped\n", p)
		}
	}
	return nil
}
