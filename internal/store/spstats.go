package store

import (
	"context"
	"fmt"
)

// SPStatistic is one property of one single-player board, as the DDL's
// Statistic declares it.
//
// All three value fields are carried because the client fills more than one of
// them and which a property actually uses is not established: the capture has
// integers, a float, and an always-empty string, with TypeValue varying in a
// way that does not obviously select between them.
type SPStatistic struct {
	Property    int8
	ValueInt    int32
	ValueString string
	ValueFloat  float32
	TypeValue   int8
	WritePolicy int8
}

// RecordSinglePlayerStats writes one WritePlayerStats report.
//
// The whole set is replaced, not merged: the client sends every property it
// tracks on each call, so what arrives is a complete statement of its own
// totals rather than a delta to fold in. See the schema comment for why
// WritePolicy is stored and not acted on.
func (s *Store) RecordSinglePlayerStats(ctx context.Context, principal uint32, board int32, stats []SPStatistic, now int64) error {
	if len(stats) == 0 {
		return nil
	}

	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return fmt.Errorf("store: recording single-player stats: %w", err)
	}
	defer tx.Rollback()

	for _, st := range stats {
		_, err := tx.ExecContext(ctx,
			`INSERT INTO sp_statistics
			        (principal, board, property, value_int, value_text, value_real,
			         type_value, write_policy, updated)
			 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
			 ON CONFLICT (principal, board, property) DO UPDATE SET
			        value_int    = excluded.value_int,
			        value_text   = excluded.value_text,
			        value_real   = excluded.value_real,
			        type_value   = excluded.type_value,
			        write_policy = excluded.write_policy,
			        updated      = excluded.updated`,
			principal, board, st.Property, st.ValueInt, st.ValueString,
			float64(st.ValueFloat), st.TypeValue, st.WritePolicy, now)
		if err != nil {
			return fmt.Errorf("store: recording property %d of board %d: %w", st.Property, board, err)
		}
	}
	return tx.Commit()
}

// SinglePlayerStats returns what a principal has recorded on one board, keyed
// by property.
func (s *Store) SinglePlayerStats(ctx context.Context, principal uint32, board int32) (map[int8]SPStatistic, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT property, value_int, value_text, value_real, type_value, write_policy
		   FROM sp_statistics WHERE principal = ? AND board = ? ORDER BY property`,
		principal, board)
	if err != nil {
		return nil, fmt.Errorf("store: reading single-player stats: %w", err)
	}
	defer rows.Close()

	out := map[int8]SPStatistic{}
	for rows.Next() {
		var st SPStatistic
		var f float64
		if err := rows.Scan(&st.Property, &st.ValueInt, &st.ValueString, &f,
			&st.TypeValue, &st.WritePolicy); err != nil {
			return nil, fmt.Errorf("store: reading a single-player stat row: %w", err)
		}
		st.ValueFloat = float32(f)
		out[st.Property] = st
	}
	return out, rows.Err()
}
