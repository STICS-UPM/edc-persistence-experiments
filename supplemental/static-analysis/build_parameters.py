#!/usr/bin/env python3
"""Build the table of candidate parameters of persistence time (static analysis, paper Sect. 6).

Writes parameters.csv and parameters.md next to this script. Code pointers:
  - EDC: tag v0.15.1 of eclipse-edc/Connector (file:line);
  - TriplEDC: the extension at the commit evaluated in the paper (both layouts), paths under
    src/main/java/org/eclipse/edc/extension/.
Operation codes are listed in OPERATIONS. "Varied" says whether the measurement campaign varied
the parameter (entity size S1-S3, population L1-L3, 1/8/32 clients); every other parameter was
held at the runtime's configuration. Expectations were written before measuring.
"""
import csv
from pathlib import Path

OPERATIONS = {
    "A1": "asset create", "A2": "asset read", "A3": "asset update", "A4": "asset delete", "A5": "asset list",
    "P1": "policy definition create", "P2": "policy definition read", "P3": "policy definition update",
    "P4": "policy definition delete", "P5": "policy definition list",
    "CD1": "contract definition create", "CD2": "contract definition read", "CD3": "contract definition update",
    "CD4": "contract definition delete", "CD5": "contract definition list",
    "N1": "negotiation initiate", "N2": "negotiation read", "N3": "negotiation list",
    "N4": "negotiation terminate", "N5": "negotiation delete",
    "AG1": "agreement read", "AG2": "agreement list", "AG3": "agreement read-negotiation",
    "T1": "transfer initiate", "T2": "transfer read", "T3": "transfer list", "T4": "transfer terminate",
    "T5": "transfer suspend", "T6": "transfer resume", "T7": "transfer deprovision",
    "I1": "provider-side negotiation progress (state machine)", "I2": "agreement creation (inside a negotiation save)",
    "I3": "consumer-side negotiation transitions (state machine)", "I4": "transfer state transitions (state machine)",
}

SIZE, POP, CONC, NO = "Yes (S1-S3)", "Yes (L1-L3)", "Yes (1, 8, 32 clients)", "No"

# TriplEDC mechanisms shared by several rows
T_SIZE = ("Jackson writes the entity as JSON (common/store/AbstractSparqlStore.java:134-142), escaped for a "
          "SPARQL literal (:162-168) and sent inside the text of one SPARQL update (QueryBuilder.java:73-89); "
          "every read parses the literal (AbstractSparqlStore.java:144-153). With the RDF layout the same "
          "update also replaces the entity's named graph with its triples (:110-117).")
T_SIZE_LEASE = ("As AS-1, through the update of the lease store (SparqlStoreLease.java:75-88; "
                "QueryBuilderLease.java:35-80), which also writes the index fields state, timestamp, type and "
                "pending on the meta-subject.")
T_POP = ("A read by id selects the literal of one meta-subject (QueryBuilder.java:91-104). With the JSON layout "
         "every other query reads all literals of the type's graph (QueryBuilder.java:59-69; "
         "AbstractSparqlStore.java:307-332) and evaluates filter, sort and paging in Java (:303-305). With the "
         "RDF layout a query without sort field whose criteria are all translated runs as one SPARQL SELECT "
         "with OFFSET and LIMIT (:285-300). Index use inside TDB2 was not analysed.")
T_FILTER = ("JSON layout: the criteria and the sort are evaluated in Java with EDC's reflection-based query "
            "resolver after reading the whole graph (AbstractSparqlStore.java:303-305). RDF layout: only "
            "equality criteria registered for translation become graph patterns (RdfStores.java:38-61: "
            "accessPolicyId, contractPolicyId, contractAgreement.id, contractAgreement.assetId); any other "
            "criterion or a sort field keeps the Java evaluation (AbstractSparqlStore.java:285-296).")
T_CONC = ("Fuseki on TDB2 admits one write transaction at a time (Apache Jena, Transactions documentation); "
          "each SPARQL operation is a separate HTTP request (sparql/StreamlineSparqlClient.java:35-66).")
T_POLL = ("Each poll leases eligible entities with one SPARQL update per polled state over the index triples "
          "(state, type, pending, lease fields) and then selects the leased ids (SparqlLeaseManager.java:59-121); "
          "the update is sent even when no entity is eligible, so idle polling writes on TDB2's single writer "
          "(deduction from the code).")
T_LOG = ("The extension logs every write query at info level, including the entity JSON "
         "(AbstractSparqlStore.java:230, 233; SparqlStoreLease.java:86).")

ROWS = [
    # id, entity, parameter, operations, EDC mechanism, TriplEDC mechanism, expectation, varied
    ("AS-1", "Asset", "Entity size (bytes)", "A1, A2, A3, A5",
     "Memory: the store keeps the Java object, no serialisation (InMemoryAssetIndex.java:159-164). PostgreSQL: "
     "Jackson writes 3 JSON columns per write (SqlAssetIndex.java:99-107, 156-162) and parses them per read "
     "(:190-201); rows wider than ~2 kB are compressed and/or moved out of line by TOAST (PostgreSQL "
     "documentation, TOAST).",
     T_SIZE,
     "Store time grows with size in PostgreSQL and the triplestore, hardly in memory. PostgreSQL may show a "
     "step around 2 kB (TOAST threshold), at level S2 (deduction).", SIZE),
    ("AS-2", "Asset", "Characters needing escaping", "A1, A3",
     "PostgreSQL passes values as JDBC parameters (SqlAssetIndex.java:99-107), no escaping in EDC code.",
     "Five string replacements over the whole JSON before it is embedded in the update "
     "(AbstractSparqlStore.java:162-168).",
     "Small extra cost in the triplestore, proportional to the JSON size (deduction).", NO),
    ("AS-3", "Asset", "Store population N (assets)", "A1-A5",
     "Memory: findById scans all values (InMemoryAssetIndex.java:73-76); queries filter all values and sort "
     "them (:60-62, 142-149). PostgreSQL: id operations use the primary key (asset-index-schema.sql:20); no "
     "other index on edc_asset.",
     T_POP,
     "Memory: linear in N for A2 and A5. PostgreSQL: roughly flat for id operations. Triplestore: lists grow "
     "with N in the JSON layout (deduction).", POP),
    ("AS-4", "Asset", "Negotiations in the store (for delete)", "A4",
     "Before deleting, the service queries negotiations whose agreement uses the asset "
     "(AssetServiceImpl.java:94-105, field contractAgreement.assetId :38). PostgreSQL: "
     "edc_contract_agreement.asset_id has no index (contract-negotiation-schema.sql:30, indexes :71-84). "
     "Memory: scans all negotiations.",
     "JSON layout: reads every negotiation and filters on contractAgreement.assetId in Java (as AS-3). RDF "
     "layout: the criterion is a join of the negotiation with its agreement's graph (RdfStores.java:60-61).",
     "A4 time grows with the number of negotiations in memory, PostgreSQL and the JSON layout (deduction).", POP),
    ("AS-5", "Asset", "Page size (limit) and offset", "A5",
     "Default limit 50 (QuerySpec.java:41). PostgreSQL: LIMIT/OFFSET (SqlQueryStatement.java:34-35, 96-102). "
     "Memory: sorts the filtered stream before skip/limit (InMemoryAssetIndex.java:60-62).",
     "JSON layout: offset and limit applied in Java after reading the whole graph "
     "(SparqlAssetIndexStore.java:123-132). RDF layout: OFFSET and LIMIT in SPARQL, without ORDER BY "
     "(AbstractSparqlStore.java:297-299).",
     "Time grows with the bytes returned in all variants; with large offsets PostgreSQL and Fuseki still read "
     "the skipped rows (deduction).", NO),
    ("AS-6", "Asset", "Filter and sort in the query", "A5",
     "PostgreSQL: criteria on properties become JSON operators on the json column (AssetMapping.java:35-73), "
     "with no index. Memory: predicates over all assets (InMemoryAssetIndex.java:142-149).",
     T_FILTER + " Assets are filtered and sorted with the rules of InMemoryAssetIndex "
     "(SparqlAssetIndexStore.java:118-132).",
     "With a filter on properties, PostgreSQL scans the table (deduction).", NO),
    ("AS-7", "Asset", "Concurrency", "A1-A5",
     "Memory: one fair read-write lock, writes exclusive (InMemoryAssetIndex.java:44-48, 84-93). PostgreSQL: "
     "pool of 8 connections by default (CommonsConnectionPoolConfig.java:89).",
     T_CONC,
     "Different saturation points per variant (deduction).", CONC),
    ("AS-8", "Asset", "Round trips per operation (fixed by code)", "A1, A3, A4",
     "PostgreSQL create: SELECT COUNT + INSERT in one transaction (SqlAssetIndex.java:92-107); delete: "
     "SELECT + DELETE (:120-127).",
     "Create and update: ASK + UPDATE (SparqlAssetIndexStore.java:41-45, 55-58); delete: ASK + SELECT + "
     "UPDATE (:79-86); separate HTTP requests, each update atomic in TDB2.",
     "Not a factor: explains fixed differences between variants.", NO),
    ("AS-9", "Asset", "Latency to the database", "All",
     "PostgreSQL is a separate process reached over the network; memory is in-process.",
     "Fuseki is a separate process reached over HTTP.",
     "Every round trip of AS-8 adds it; fixed by running all containers on the same host.", NO),
    ("AS-10", "Asset", "Log level of the extension", "All (triplestore)",
     "Not applicable.",
     T_LOG + " The asset is also logged on create (SparqlAssetIndexStore.java:44).",
     "Extra cost only in the triplestore, growing with size (deduction).", NO),
    ("AS-11", "Asset", "Id format", "All (triplestore)",
     "Not applicable: ids are column values.",
     "An id that is an absolute IRI is used as the subject; an id without ':' is prefixed with the base "
     "namespace; any other id is rejected (AbstractSparqlStore.java:183-194).",
     "Fixed for all variants by the data generator.", NO),
    ("AS-12", "Asset", "Number of properties at fixed size", "A1, A2",
     "Jackson cost depends on structure as well as bytes.",
     "As AS-1.",
     "Expected small (deduction).", NO),
    ("PD-1", "Policy definition", "Entity size (bytes)", "P1, P2, P3, P5",
     "Memory: keeps the Java object in a ConcurrentHashMap, no serialisation "
     "(InMemoryPolicyDefinitionStore.java:38, 59-74). PostgreSQL: Jackson writes six JSON columns "
     "(permissions, prohibitions, duties, profiles, extensible_properties, private_properties; "
     "policy-definition-schema.sql:21-25, 31) per write (SqlPolicyDefinitionStore.java:141-189) and parses "
     "them per read (:191-212); TOAST above ~2 kB per row.",
     T_SIZE,
     "As AS-1: grows with size in PostgreSQL and the triplestore, hardly in memory (deduction).", SIZE),
    ("PD-2", "Policy definition", "Number of rules and constraints", "P1, P3 (+ P2, P5 via parsing)",
     "Create and update run policy validation when edc.policy.validation.enabled is true, the default "
     "(PolicyDefinitionServiceImpl.java:112-130, 146-151; ControlPlaneServicesExtension.java:104), in all "
     "variants. Jackson cost depends on the number of objects as well as bytes.",
     "As AS-1.",
     "Common cost growing with the number of rules (deduction).", NO),
    ("PD-3", "Policy definition", "Store population N (policies)", "P1-P5",
     "Memory: hash lookup, constant time (InMemoryPolicyDefinitionStore.java:46-52). PostgreSQL: primary key "
     "plus a second unique index on the same column (policy-definition-schema.sql:33, 43-44), so each insert "
     "maintains two indexes (deduction).",
     T_POP,
     "Roughly flat for id operations in memory and PostgreSQL (deduction).", POP),
    ("PD-4", "Policy definition", "Contract definitions in the store (for delete)", "P4",
     "Before deleting, the service runs two contract definition queries filtered by contractPolicyId and "
     "accessPolicyId (PolicyDefinitionServiceImpl.java:85-104). PostgreSQL: access_policy_id and "
     "contract_policy_id have no index (contract-definition-schema.sql:22-23; only the primary key, :27). "
     "Memory: filters the contract definitions in memory.",
     "JSON layout: each query reads every contract definition and filters in Java (as PD-3). RDF layout: both "
     "criteria are translated to graph patterns (RdfStores.java:40-41).",
     "P4 grows with the number of contract definitions in memory, PostgreSQL and the JSON layout "
     "(deduction).", POP),
    ("PD-5", "Policy definition", "Page size, filter and sort", "P5",
     "PostgreSQL: a filter on policy.permissions/prohibitions/obligations/profiles/extensibleProperties "
     "unnests the JSON array with json_array_elements (PostgresDialectStatements.java:49-71; "
     "PostgresDialect.java:32-34). Memory: lazy filter, skip and limit, and sorts only when a sort field is "
     "given (ReflectionBasedQueryResolver.java:62-80), unlike assets.",
     T_FILTER,
     "With a filter on rules, PostgreSQL cost grows with N x rules (deduction).", NO),
    ("PD-6", "Policy definition", "Concurrency", "P1-P5",
     "Memory: no lock, ConcurrentHashMap operations (InMemoryPolicyDefinitionStore.java:38, 59-82), unlike "
     "the asset index. PostgreSQL: pool of 8 (CommonsConnectionPoolConfig.java:89).",
     T_CONC,
     "Memory should scale better for policies than for assets (deduction).", CONC),
    ("PD-7", "Policy definition", "Round trips per operation (fixed by code)", "P1, P3, P4",
     "PostgreSQL create: SELECT of the whole row + INSERT in one transaction "
     "(SqlPolicyDefinitionStore.java:99-110); update: SELECT outside the transaction + UPDATE (:113-122); "
     "delete: SELECT + DELETE (:125-138).",
     "Create and update: ASK + UPDATE (SparqlPolicyDefinitionStore.java:43-46, 53-56); delete: SELECT + "
     "UPDATE (:76-81).",
     "Not a factor: explains fixed differences.", NO),
    ("PD-8", "Policy definition", "Policy validation setting", "P1, P3",
     "edc.policy.validation.enabled, default true (ControlPlaneServicesExtension.java:104); applied in "
     "PolicyDefinitionServiceImpl.java:146-151.",
     "Same (service layer).",
     "Held at the default (true) for all variants.", NO),
    ("PD-9", "Policy definition", "Log level, id format, latency", "All",
     "As AS-9.", "As AS-9, AS-10 and AS-11.", "As for assets.", NO),
    ("CD-1", "Contract definition", "Entity size (bytes)", "CD1, CD2, CD3, CD5",
     "Grows with the assets_selector criteria. Memory: object in a ConcurrentHashMap, no serialisation "
     "(InMemoryContractDefinitionStore.java:39, 57-71). PostgreSQL: two JSON columns, assets_selector and "
     "private_properties (contract-definition-schema.sql:24-25), written with Jackson "
     "(SqlContractDefinitionStore.java:154-177) and parsed per read (:142-152); TOAST above ~2 kB per row.",
     T_SIZE + " The definition is also logged on create (SparqlContractDefinitionStore.java:44).",
     "As AS-1 (deduction).", SIZE),
    ("CD-2", "Contract definition", "Number of selector criteria at fixed size", "CD1, CD2",
     "assets_selector is a List<Criterion> parsed by Jackson (SqlContractDefinitionStore.java:49-50, 148); "
     "cost depends on the number of objects as well as bytes.",
     "As AS-1.",
     "Expected small (deduction).", NO),
    ("CD-3", "Contract definition", "Store population N", "CD1-CD5",
     "Memory: hash lookup (InMemoryContractDefinitionStore.java:52-54); listing through the lazy query "
     "resolver (:47-49; ReflectionBasedQueryResolver.java:62-80). PostgreSQL: primary key only "
     "(contract-definition-schema.sql:27).",
     T_POP,
     "Roughly flat for id operations in memory and PostgreSQL (deduction).", POP),
    ("CD-4", "Contract definition", "Page size, filter and sort", "CD5",
     "PostgreSQL: a filter on assetsSelector unnests the JSON array with json_array_elements "
     "(PostgresDialectStatements.java:41-51; PostgresDialect.java:32-34); filters on "
     "accessPolicyId/contractPolicyId hit columns without index (contract-definition-schema.sql:22-23). "
     "Memory: lazy filter.",
     T_FILTER,
     "With a filter, PostgreSQL scans the table (deduction).", NO),
    ("CD-5", "Contract definition", "Concurrency", "CD1-CD5",
     "Memory: no lock (InMemoryContractDefinitionStore.java:39). PostgreSQL: pool of 8 "
     "(CommonsConnectionPoolConfig.java:89).",
     T_CONC, "As PD-6 (deduction).", CONC),
    ("CD-6", "Contract definition", "Round trips per operation (fixed by code)", "CD1, CD3, CD4",
     "PostgreSQL create: COUNT + INSERT (SqlContractDefinitionStore.java:89-104); update: COUNT + UPDATE "
     "(:106-120); delete: SELECT + DELETE (:122-140). The service adds no checks on other entities "
     "(ContractDefinitionServiceImpl.java:58-90), unlike asset and policy delete.",
     "Create and update: ASK + UPDATE (SparqlContractDefinitionStore.java:41-64); delete: ASK + SELECT + "
     "UPDATE (:75-83).",
     "Not a factor: explains fixed differences.", NO),
    ("CD-7", "Contract definition", "Log level, id format, latency", "All",
     "As AS-9.", "As AS-9, AS-10 and AS-11.", "As for assets.", NO),
    ("NG-1", "Contract negotiation", "Entity size (bytes): offer policy and agreement policy", "N1-N5, I1-I3",
     "The policy of the offer is stored inside contract_offers (JSON), next to callback_addresses, "
     "trace_context and protocol_messages (contract-negotiation-schema.sql:56-58, 60); the agreement policy "
     "goes to edc_contract_agreement.policy (JSON, :30). Memory: copy of the Java object, no serialisation "
     "(InMemoryStatefulEntityStore.java:67-73, 102-108). PostgreSQL: upsert of the whole row with four JSON "
     "columns on every save (SqlContractNegotiationStore.java:135-156), parsed on every read (:271-297); TOAST "
     "above ~2 kB per row.",
     T_SIZE_LEASE + " The negotiation and its agreement are written as two literals "
     "(SparqlContractNegotiationStore.java:177-203).",
     "As AS-1: grows with size in PostgreSQL and the triplestore, hardly in memory (deduction).", SIZE),
    ("NG-2", "Contract negotiation", "Store population N", "N2, N3, N5, I1, I3",
     "Memory: findById is a hash lookup (InMemoryStatefulEntityStore.java:67-73), but every state-machine "
     "poll scans and sorts all negotiations under a global write lock (nextNotLeased, :76-88), and "
     "findContractAgreement scans all negotiations (InMemoryContractNegotiationStore.java:58-65). PostgreSQL: "
     "index on (state, state_timestamp) for the poll (contract-negotiation-schema.sql:84), primary key for id.",
     T_POP + " " + T_POLL + " findContractAgreement is a read by id in the agreement graph "
     "(SparqlContractNegotiationStore.java:72-75).",
     "Memory: background polling cost grows linearly with N even when idle; PostgreSQL roughly flat "
     "(deduction).", POP),
    ("NG-3", "Contract negotiation", "State of the background population (final vs active)", "All, background",
     "The state machine polls only non-final states of its own type that are not pending "
     "(AbstractContractNegotiationManager.java:57-64). Negotiations left in active states are processed again "
     "and again (DSP calls, saves) and add load during the measurement.",
     "Same (EDC state machine); the type and pending criteria are evaluated on index triples "
     "(SparqlLeaseManager.java:54-64).",
     "Background load if the population is not in final states (deduction).", NO),
    ("NG-4", "Contract negotiation", "State-machine polling: iteration wait and batch size", "All, background",
     "Defaults: iteration wait 1000 ms, batch 20, retry limit 7 (StateMachineConfiguration.java:58-60). With "
     "nothing to do, each loop waits and polls again (StateMachineManager.java:114-129). Consumer manager "
     "polls 6 states (ConsumerContractNegotiationManagerImpl.java:88-96), provider manager 7 "
     "(ProviderContractNegotiationManagerImpl.java:56-62): idle store traffic that overlaps every measured "
     "request, also of other entities.",
     T_POLL,
     "Constant background per back-end, held at the defaults (deduction).", NO),
    ("NG-5", "Contract negotiation", "With or without agreement", "N2, N3, N5, AG1-AG3",
     "Reads join the agreement table (findById: LEFT OUTER JOIN, BaseSqlDialectStatements.java:45-48; list: "
     "LEFT JOIN, :150-152). Save also upserts the agreement when present (SqlContractNegotiationStore.java:"
     "119-133). Delete only allowed if TERMINATED and without agreement (ContractNegotiationServiceImpl.java:"
     "105-120); the SQL delete also requires agreement_id IS NULL (BaseSqlDialectStatements.java:99-102).",
     "Save writes the agreement in a second update after the negotiation (SparqlContractNegotiationStore.java:"
     "191-204). With the RDF layout the negotiation's graph links to the agreement's subject "
     "(RdfStores.java:51-58).",
     "Rows with agreement cost one more join or write (deduction).", NO),
    ("NG-6", "Contract negotiation", "Page size, filter and sort (list)", "N3",
     "PostgreSQL indexes: id (primary key plus duplicate unique index, contract-negotiation-schema.sql:39-41, "
     "74-75), correlation_id (:71-72), agreement_id (:80-81), (state, state_timestamp) (:84). No index on "
     "counterparty_id, type or participant_context_id. Filters on contractAgreement.* go through the joined "
     "table; asset_id there has no index (:29). Default limit 50 (QuerySpec.java:41). Memory: lazy query "
     "resolver.",
     T_FILTER,
     "Filter on an unindexed column: table scan in PostgreSQL (deduction).", NO),
    ("NG-7", "Contract negotiation", "Round trips per operation (fixed by code)", "N1, N2, N4, N5",
     "PostgreSQL save: [agreement upsert] + negotiation upsert + breakLease (SELECT lease + DELETE) in one "
     "transaction (SqlContractNegotiationStore.java:115-164; SqlLeaseContext.java:62-77). Terminate (N4): "
     "findByIdAndLease (SELECT + lease upsert) then save (EntityCommandHandler.java:37, 50; "
     "SqlContractNegotiationStore.java:100-112). Delete (N5): service findById, store findById again, lease "
     "upsert, DELETE, breakLease (ContractNegotiationServiceImpl.java:105-120; SqlContractNegotiationStore."
     "java:178-203). Poll: one query plus one agreement SELECT and one lease upsert per returned row, on two "
     "connections (:78-97, 260-269). Memory: hash map plus lease map.",
     "Save: negotiation update, agreement update when present, lease release: two or three updates "
     "(SparqlContractNegotiationStore.java:175-208). findByIdAndLease: ASK + lease update + ASK + SELECT "
     "(:151-172; SparqlLeaseManager.java:159-200). Delete: ASK + UPDATE + lease release "
     "(SparqlContractNegotiationStore.java:78-97).",
     "Not a factor: explains fixed differences between back-ends.", NO),
    ("NG-8", "Contract negotiation", "Counterparty connector", "N1, N4, N5, I1, I3",
     "N1 returns after the first save, but the negotiation then progresses through DSP with the provider in "
     "the background (I1, I3). N5 needs a TERMINATED negotiation, which needs the counterparty to answer the "
     "termination or the retries to run out (AbstractContractNegotiationManager.java:66-109).",
     "Same.",
     "The provider's back-end and network add background load and set-up time; held fixed (deduction).", NO),
    ("NG-9", "Contract negotiation", "Concurrency", "All",
     "Memory: global write lock for every poll and lease (InMemoryStatefulEntityStore.java:54, 76-99), so "
     "polling competes with requests. PostgreSQL: pool of 8 (CommonsConnectionPoolConfig.java:89); each poll "
     "holds two connections (SqlContractNegotiationStore.java:85-86).",
     T_CONC + " The lease updates of the state machines share the single writer with the requests.",
     "Under concurrency, polling and requests compete for the lock, the pool or the writer (deduction).", CONC),
    ("NG-10", "Contract negotiation", "Log level, id format, latency", "All",
     "As AS-9.", "As AS-9, AS-10 and AS-11 (SparqlStoreLease.java:86).", "As for assets.", NO),
    ("AG-1", "Contract agreement", "Entity size (bytes): agreement policy", "AG1, AG2, AG3, I2",
     "The agreement policy is the only JSON column of edc_contract_agreement (contract-negotiation-schema.sql:"
     "30), written by the negotiation save (SqlContractNegotiationStore.java:119-133) and parsed on every "
     "read (:243-254). Memory: copy of the negotiation object.",
     "The agreement is its own JSON literal in the agreements graph, written by the negotiation save "
     "(SparqlContractNegotiationStore.java:191-204); as AS-1 otherwise.",
     "As AS-1 (deduction).", SIZE),
    ("AG-2", "Contract agreement", "Store population: agreements and negotiations", "AG1, AG2, AG3",
     "Memory: findContractAgreement and queryAgreements scan all negotiations, with or without agreement "
     "(InMemoryContractNegotiationStore.java:58-65, 87-96), so their cost depends on the negotiation "
     "population, not on the number of agreements. PostgreSQL: primary key on agr_id (contract-negotiation-"
     "schema.sql:21-23) plus a duplicate unique index (:77-78) and a unique index on (agr_agreement_id, "
     "agr_participant_context_id) (:33).",
     "findContractAgreement reads the agreement by id (SparqlContractNegotiationStore.java:72-75); the list "
     "is as AS-3 over the agreements graph.",
     "Memory: linear in the number of negotiations; PostgreSQL roughly flat (deduction).", POP),
    ("AG-3", "Contract agreement", "Page size, filter and sort (list)", "AG2",
     "Filterable fields: id, agreementId, providerId, consumerId, contractSigningDate, assetId, "
     "participantContextId and policy (JSON) (ContractAgreementMapping.java:39-46). Indexed: agr_id and "
     "(agr_agreement_id, agr_participant_context_id) only; asset_id, provider_agent_id, consumer_agent_id "
     "and signing_date have no index (contract-negotiation-schema.sql:19-34). Default limit 50 "
     "(QuerySpec.java:41).",
     T_FILTER,
     "Filter on assetId or providerId: table scan in PostgreSQL (deduction).", NO),
    ("AG-4", "Contract agreement", "Read the negotiation of an agreement (AG3)", "AG3",
     "The service queries negotiations with contractAgreement.id = X and takes the first "
     "(ContractAgreementServiceImpl.java:57-61). PostgreSQL: negotiation LEFT JOIN agreement filtered on "
     "agr.agr_id (ContractNegotiationMapping.java:45; BaseSqlDialectStatements.java:150-152), primary key on "
     "the agreement and index on agreement_id (contract-negotiation-schema.sql:80-81). Memory: lazy filter "
     "over all negotiations, stops at the first match.",
     "JSON layout: reads every negotiation and filters in Java. RDF layout: the criterion matches "
     "edc:contractAgreementId in the negotiation graphs (RdfStores.java:59).",
     "Memory: cost depends on where the match is in the map; JSON layout grows with the negotiations "
     "(deduction).", POP),
    ("AG-5", "Contract agreement", "Agreement reads on the transfer path (cross-entity)", "T1, I4",
     "Consumer transfer initiation calls findContractAgreement (TransferProcessServiceImpl.java:132); the "
     "provider, on a transfer request, queries agreements by participantContextId and agreementId "
     "(TransferProcessProtocolServiceImpl.java:373-380) and by contract id later (:320-325); the policy "
     "archive reads agreements too (PolicyArchiveImpl.java:32-45).",
     "findContractAgreement is a read by id (SparqlContractNegotiationStore.java:72-75); the provider's "
     "query by criteria is as AS-3.",
     "Transfer times include agreement lookups; in memory they grow with the negotiation population "
     "(deduction).", NO),
    ("AG-6", "Contract agreement", "No direct writes", "I2",
     "Agreements are created only inside a negotiation save: provider builds it in processAgreeing "
     "(ProviderContractNegotiationManagerImpl.java:145-152), consumer stores it on the agreement message "
     "(ContractNegotiationProtocolServiceImpl.java:313). Upsert into edc_contract_agreement in the same "
     "transaction (SqlContractNegotiationStore.java:119-133). Ids are random UUIDs (ContractAgreement.java:"
     "221-227).",
     "Written by the negotiation save as a separate update (SparqlContractNegotiationStore.java:191-204).",
     "Write cost is part of NG-7, not a separate factor.", NO),
    ("AG-7", "Contract agreement", "Log level, id format, latency", "All",
     "As AS-9.", "As AS-9, AS-10 and AS-11.", "As for assets.", NO),
    ("TR-1", "Transfer process", "Entity size (bytes)", "T1-T7, I4",
     "Ten JSON columns: trace_context, resource_manifest, provisioned_resource_set, content_data_address, "
     "deprovisioned_resources, private_properties, callback_addresses, protocol_messages, data_destination, "
     "dataplane_metadata (transfer-process-schema.sql:26-45). The whole row is upserted on every save "
     "(SqlTransferProcessStore.java:118-156). Size can be set through dataDestination and privateProperties "
     "of the request. Memory: object copy.",
     T_SIZE_LEASE + " The store writes and reads the JSON with its own mapper, which keeps the fields EDC's "
     "default mapper leaves out (SparqlTransferProcessStore.java:50-53).",
     "As AS-1 (deduction).", SIZE),
    ("TR-2", "Transfer process", "Store population N (transfers)", "T1-T3, I4",
     "Memory: findById is a hash lookup, but findForCorrelationId filters all transfers "
     "(InMemoryTransferProcessStore.java:44-48) and every poll scans and sorts all transfers under a global "
     "write lock (InMemoryStatefulEntityStore.java:76-88). PostgreSQL: findById by primary key through the "
     "query builder (SqlTransferProcessStore.java:209-214); findForCorrelationId filters on correlation_id, "
     "which has no index (transfer-process-schema.sql:38, 56), so it scans the table; it runs on every T1 "
     "(TransferProcessManagerImpl.java:138) and on every transfer request the provider receives "
     "(TransferProcessProtocolServiceImpl.java:160).",
     "findForCorrelationId selects the meta-subject by its edc:correlationId index triple "
     "(SparqlTransferProcessStore.java:202-228); lists as AS-3; polling as NG-2.",
     "T1 grows linearly with N in memory and PostgreSQL (deduction).", POP),
    ("TR-3", "Transfer process", "Negotiation population (cross-entity)", "T1, I4",
     "T1 reads the agreement twice: in the service (TransferProcessServiceImpl.java:132) and through the "
     "policy archive (TransferProcessManagerImpl.java:143; PolicyArchiveImpl.java:32-45). In memory each "
     "read scans all negotiations (AG-2).",
     "Both reads are reads by id (SparqlContractNegotiationStore.java:72-75).",
     "Memory: T1 grows with the number of negotiations; PostgreSQL and triplestore flat (deduction).", POP),
    ("TR-4", "Transfer process", "State machine: background state and polling", "All, background",
     "One manager polls 14 states for both roles (TransferProcessManagerImpl.java:173-190) with the defaults "
     "of NG-4 (StateMachineConfiguration.java:58-60); only non-pending entities in those states are picked "
     "(:612-615).",
     T_POLL,
     "As NG-3 and NG-4 (deduction).", NO),
    ("TR-5", "Transfer process", "Page size, filter and sort (list)", "T3",
     "Only indexes: primary key and (state, state_time_stamp) (transfer-process-schema.sql:19, 56). No index "
     "on correlation_id, asset_id, contract_id, type or participant_context_id. Default limit 50 "
     "(QuerySpec.java:41).",
     T_FILTER + " No transfer criterion is translated.",
     "Filter on assetId or contractId: table scan in PostgreSQL (deduction).", NO),
    ("TR-6", "Transfer process", "Round trips per operation (fixed by code)", "T1, T4-T7",
     "T1: agreement read in the service, correlation-id query, agreement read in the policy archive, then "
     "save = upsert + breakLease (SELECT + DELETE) (TransferProcessServiceImpl.java:126-160; "
     "TransferProcessManagerImpl.java:136-170; SqlTransferProcessStore.java:118-156). T4-T7: "
     "findByIdAndLease + save through the command handler (EntityCommandHandler.java:37, 50), each only if "
     "the state allows it (TerminateTransferCommandHandler.java:38-45, SuspendTransferCommandHandler.java:"
     "38-45, ResumeTransferCommandHandler.java:41-48, DeprovisionRequestCommandHandler.java:42-49).",
     "Save: entity update + lease release (SparqlTransferProcessStore.java:62-80). findByIdAndLease: ASK + "
     "lease update + ASK + SELECT (:93-113; SparqlLeaseManager.java:159-200).",
     "Not a factor: explains fixed differences.", NO),
    ("TR-7", "Transfer process", "Counterparty and data plane", "T1, T4-T7, I4",
     "After T1 the transfer progresses with the provider and its data plane. T5 needs a started transfer, T6 "
     "a suspended one, T7 one that can be deprovisioned, so set-up depends on the data flow.",
     "TriplEDC also provides the data plane instance store (SparqlDataPlaneInstanceStore), which is on this "
     "path and was not analysed.",
     "Background load and set-up time from the counterparty and data plane; held fixed (deduction).", NO),
    ("TR-8", "Transfer process", "Concurrency", "All",
     "Memory: global write lock for polls and leases (InMemoryStatefulEntityStore.java:54, 76-99). "
     "PostgreSQL: pool of 8 (CommonsConnectionPoolConfig.java:89).",
     T_CONC, "As NG-9 (deduction).", CONC),
    ("TR-9", "Transfer process", "Log level, id format, latency", "All",
     "As AS-9.", "As AS-9, AS-10 and AS-11 (SparqlStoreLease.java:86).", "As for assets.", NO),
]

HEAD = ["ID", "Entity", "Parameter", "Operations", "Mechanism in EDC 0.15.1 (in-memory and SQL stores)",
        "Mechanism in TriplEDC", "Expectation before measuring", "Varied in the campaign"]


def main():
    here = Path(__file__).parent
    assert len(ROWS) == 54 and len({r[0] for r in ROWS}) == 54
    with (here / "parameters.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HEAD)
        w.writerows(ROWS)
    md = ["# Candidate parameters of persistence time", "",
          "Static analysis of every persistence path of EDC 0.15.1 and TriplEDC: anything in the code that "
          "can change the time of an operation. 54 parameters over six entity types. EDC pointers refer to "
          "tag v0.15.1 of the EDC Connector repository; TriplEDC pointers to the evaluated commit, under "
          "`src/main/java/org/eclipse/edc/extension/`. Expectations were written before measuring; "
          "\"(deduction)\" marks those not checked against a source. The campaign varied entity size, "
          "population and concurrency; every other parameter was held at the runtime's configuration.", "",
          "## Operation codes", "",
          "| Code | Operation |", "|---|---|", *[f"| {k} | {v} |" for k, v in OPERATIONS.items()], ""]
    entity = None
    for r in ROWS:
        if r[1] != entity:
            entity = r[1]
            md += [f"## {entity}", ""]
        md += [f"### {r[0]}: {r[2]}", "",
               f"- **Operations:** {r[3]}",
               f"- **EDC 0.15.1:** {r[4]}",
               f"- **TriplEDC:** {r[5]}",
               f"- **Expectation:** {r[6]}",
               f"- **Varied in the campaign:** {r[7]}", ""]
    (here / "parameters.md").write_text("\n".join(md))
    print(f"wrote {len(ROWS)} parameters")


if __name__ == "__main__":
    main()
