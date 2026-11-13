# Bounded RAG planning candidates

Independent new Runtime router, not included in main and not wired into v4 planning. GET `/v1/builder/rag/candidate-profiles` accepts no query selectors. Signed current terminal human and existing development RAG authorization are inherited from the original factory.

One latest currently accessible indexed document; maximum keyword and neural_generation candidates. Complete original verified factory profile is retained, with filename/document pin and required model/index digests. Each profile_ref is SHA256 of UTF-8 canonical JSON (sorted keys, compact separators, Unicode retained, finite numbers). Items maximum 6KiB, full response maximum16KiB. No document content, machine path, weights inventory or original model prompt is returned.

Empty source returns explicit unavailable entries. Missing neural models/index yields a separate unavailable mode, without substituting keyword as neural success. Final source/ACL is rechecked after slow work; revocation discards earlier candidates. Whole HTTP operation uses a25s wall deadline. Native neural verification may recompute embeddings; timeout does not promise physical cancellation of its worker thread. No index creation, answering, download or business write is performed.

Pure apply_observed_profile accepts an exactly observed ref/profile pair, returns a copied draft and preserves unknown extension fields. Its read-set is the full observed profile and original config/execution selectors. Write-set is model_alias, harness, config.data_class, config.tools, config.synthetic_rag. It rejects existing incompatible tools/Skills/resources/standalone or other pipelines, different RAG binding and private/internal downgrade; no silent cleanup. This observation is not action authorization. Original save/preflight/Run must revalidate current access.

Validation:15 focused tests passed, Ruff with E501 ignored passed. Tests substitute factories and do not establish real neural model availability or perform inference. Module/source hashes are frozen in model/rag-candidates-module-freeze.json. New router still requires root integration; v4 prompt/schema/PlanInput/patch/model locks remain unchanged.
