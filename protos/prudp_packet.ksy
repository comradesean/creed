meta:
  id: prudp_packet
  title: Quazal PRUDP packet (Assassin's Creed Brotherhood, PS3)
  file-extension: prudp
  endian: le
  bit-endian: be

doc: |
  PRUDP is Quazal's reliable datagram layer. It carries RMC calls between the
  game and the server on UDP ports 21030 (authentication) and 21031 (secure
  Rendez-Vous services).

  Everything is little endian, including on the PlayStation 3, which is a
  big-endian machine. This is confirmed rather than assumed: the client sends a
  Quazal string length of 0x000c ahead of an eleven-character name plus its
  terminator, which only reads correctly little endian.

  Several packets may be laid end to end in a single UDP datagram.

doc-ref: |
  Verified against captures of the retail PS3 client (BLUS30537) under RPCS3.

seq:
  - id: source_vport
    type: vport
    doc: Where the packet came from.

  - id: dest_vport
    type: vport
    doc: Where it is going.

  - id: type_and_flags
    type: u1
    doc: |
      The low three bits are the packet type; the upper five are flags.

  - id: connection_session_id
    type: u1

  - id: signature
    type: u4
    doc: |
      The connection signature the peer expects to see quoted back. Servers in
      this family treat it as an opaque token and do not verify it.

  - id: sequence_id
    type: u2
    doc: |
      Numbered per substream. A connection keeps four independent counters: the
      player and telemetry virtual ports are separate connections, and within
      each the reliable and unreliable substreams count separately.

  - id: connection_signature
    type: u4
    if: packet_type == packet_type::syn or packet_type == packet_type::connect

  - id: part_number
    type: u1
    if: packet_type == packet_type::data
    doc: |
      Fragment index within one RMC message. Fragments are numbered from one and
      the final fragment is numbered zero, which is what marks the end.

  - id: payload_size
    type: u2
    if: has_size

  - id: payload
    size: 'has_size ? payload_size : _io.size - _io.pos - 1'
    doc: |
      Sealed payload; see the payload_layout type below for what is inside.
      Kaitai cannot express the decryption, so this stays opaque here.

      When the size is not explicit the payload runs to the checksum byte, which
      can only be resolved when the packet is the last in its datagram. Packets
      that share a datagram set has_size.

  - id: checksum
    type: u1
    doc: |
      See the checksum notes in docs/transport.md. The buffer is summed as 32-bit
      words, the four bytes of that sum are folded together, and any trailing
      bytes plus a per-stream constant are added.

      The constant is the byte sum of the title's access key on the secure
      stream and zero on every other stream. Brotherhood's access key is
      "HgBfd54p", giving 0x94.

instances:
  packet_type:
    value: 'type_and_flags & 0x07'
    enum: packet_type

  flags:
    value: 'type_and_flags >> 3'

  flag_ack:
    value: '(flags & 1) != 0'
  flag_reliable:
    value: '(flags & 2) != 0'
  flag_need_ack:
    value: '(flags & 4) != 0'
  has_size:
    value: '(flags & 8) != 0'

  # Bit 0x80 of the type/flags byte, which is bit 4 of flags once shifted.
  # Quazal's own packet formatter at 0x1456800 prints one letter per flag -- R
  # for reliable, A for ack, W for need-ack -- and prints this one as V, which
  # is the only name the binary gives it. It does not change a packet's layout.
  # Its sole effect is at 0x145d338: when a per-stream setting is enabled and
  # several packets are coalesced into one datagram, packets carrying this bit
  # accumulate into a different buffer from those without it.
  flag_v:
    value: '(flags & 16) != 0'

  is_encrypted:
    value: 'source_vport.stream == stream_type::rv_sec'
    doc: Only the secure stream is RC4 encrypted.

types:
  vport:
    doc: |
      A virtual port: a stream type in the high nibble and a port number in the
      low nibble. Port 15 is the player connection and port 14 is telemetry;
      they are independent connections over the same socket.
    seq:
      - id: raw
        type: u1
    instances:
      stream:
        value: 'raw >> 4'
        enum: stream_type
      port:
        value: 'raw & 0x0f'

  payload_layout:
    doc: |
      The shape of a payload once decrypted. This type is not reachable by
      parsing, because recovering the bytes requires RC4 with the title key
      "CD&ML", which Kaitai cannot perform. It is here to document the framing.

      The leading byte is a compression count: zero means the remainder is
      stored verbatim, and any other value means the remainder is a single zlib
      stream.
    seq:
      - id: compression_count
        type: u1
      - id: body
        size-eos: true

  connect_payload:
    doc: |
      The body of a CONNECT packet on the secure stream, after decryption.

      The ticket body is the opaque blob the client received inside its Kerberos
      ticket and forwards without inspecting. It is meant for the server being
      connected to, which is how a session key reaches the secure port from the
      authentication port without the two sharing any state.
    seq:
      - id: len_ticket_body
        type: u4
      - id: ticket_body
        size: len_ticket_body
      - id: len_sealed
        type: u4
        doc: Counts the trailing HMAC as well as the ciphertext.
      - id: ciphertext
        size: len_sealed - 16
        doc: |
          RC4 under the session key from the ticket. Decrypts to a
          connect_challenge.
      - id: hmac
        size: 16

  connect_challenge:
    doc: |
      What the CONNECT ciphertext decrypts to. The server proves it holds the
      session key by replying with the challenge plus one.
    seq:
      - id: principal
        type: u4
      - id: connection_id
        type: u4
      - id: challenge
        type: u4

enums:
  packet_type:
    0: syn
    1: connect
    2: data
    3: disconnect
    4: ping
    5: user
    6: route
    7: raw

  # The names above come from the client's own packet-name table: the jump
  # table at 0x14569e8 with targets running 0x1456adc to 0x1456b68. Type 5 was
  # previously called nat_ping here, which the binary does not support.
  #
  # Type 7 is special-cased throughout the client's transport -- 0x1455e40
  # skips header serialisation for it entirely, and 0x1455d00 skips the size
  # flag -- so a raw packet is not merely an unusual type but a different
  # framing. Nothing in this server sends or expects 5, 6 or 7.

  stream_type:
    0: unused
    1: do
    2: rv
    3: rv_sec
    4: sbmgmt
    5: nat
    6: session_discovery
    7: nat_echo
    8: routing

  # The client's stream-type name strings sit contiguously at 0x1d31408 to
  # 0x1d31468: Routing, Unknown!, DO, RV, RVSec, SBMGMT, NAT, SessionDiscovery,
  # NATEcho. Nine names. Entries this file used to carry beyond them -- game,
  # rv_secure, relay, and the old_rv_sec spelling -- are not attested anywhere
  # in this binary and came from elsewhere.
  #
  # A virtual port byte is (stream << 4) | sid, which the client assembles at
  # 0x1443170. Stream 3 is the secure stream that carries RMC, which is why
  # every vport we see is 0x3n.
  #
  # This is also why a station URL must carry a stream key. A URL without one
  # assembles to (0 << 4) | sid, and stream 0 is "unused" -- so a peer handed
  # such a URL addresses its packets to a stream that is not a transport. It
  # fails as silence rather than as an error.
