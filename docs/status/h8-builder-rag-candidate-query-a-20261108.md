# Bounded RAG filename selection

Added optional single query to GET/v1/builder/rag/candidate-profiles. Omitted query preserves prior latest-one behavior and success response shape. Query is the original nonblank1..2000-character string; no normalization, trimming, aliases or extra caller selectors are accepted.

The factory observes at most five currently authorized indexed documents. Exact case-sensitive Unicode filename substrings are matched by document ID. One match selects that document, including nonlatest sources. Duplicate filenames, nested substrings matching multiple documents and multiple explicit filenames produce409 RAG_CANDIDATES_AMBIGUOUS without any profile selection. Zero matches retains latest partial observation with its actual filename and complete:false; it does not claim the requested file exists. Older sources outside the five-document window and case-variant aliases are deliberately not searched or guessed.

Only the selected document receives the existing keyword/neural_generation verification. Missing neural dependencies remain explicitly unavailable. Final current ACL/pins are rechecked; no index construction, answer generation, download, save or permission change is performed. Existing6KiB items/16KiB response/25s wall budget remains. Neural verification may still recompute embeddings and timeout is not a physical-thread-stop promise.

Validation:16 new real signed HTTP/SQLite tests plus15 prior pure tests passed. They cover nonlatest selection, exact no-query compatibility, zero matches, duplicates, overlapping names, bounded five-document window, query rejection, cross-human filtering and real second-connection ACL revocation. Test documents lacked neural indexes, so no native model ran. Ruff with E501 ignored passed.

V6 prompt/schema/compiler and prior scores were not changed. The already loaded checkpoint4 product process does not include this selector; actual product validation requires a new fixture. Freeze: docs/evidence/h8-mainline-20261107/model/rag-candidate-query-full-message-freeze.json. Future fresh native driver runs must capture these new source hashes rather than overwrite previous evidence.

Original1k selector freeze is retained separately. Follow-up full-message limit2000 preserves a filename beyond the first1000 characters;2000 succeeds and2001 rejects. Console tool-discovery capabilities.query stays1k; this selector only receives its distinct original-message rag_query.
