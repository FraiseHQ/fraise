# Changelog

## [0.5.0](https://github.com/FraiseHQ/fraise/compare/python/v0.4.1...python/v0.5.0) (2026-12-21)


### ⚠ BREAKING CHANGES

* **python:** package metadata for fraise-sdk and fraise-mcp ([#712](https://github.com/FraiseHQ/fraise/issues/712))

### Features

* **python:** agent remember tools take said and occurred ([#733](https://github.com/FraiseHQ/fraise/issues/733)) ([0b2ffbe](https://github.com/FraiseHQ/fraise/commit/0b2ffbe00434e3c2a745676ee6236dea5bec03e9))
* **python:** retry 429 and 503 with backoff ([#765](https://github.com/FraiseHQ/fraise/issues/765)) ([10a58b4](https://github.com/FraiseHQ/fraise/commit/10a58b49eef329af33638aa4c86b64d114082cff))


### Maintenance

* **python:** package metadata for fraise-sdk and fraise-mcp ([#712](https://github.com/FraiseHQ/fraise/issues/712)) ([78ed65c](https://github.com/FraiseHQ/fraise/commit/78ed65c03181e6c251888d78a500c0f22236b876))

## [0.4.1](https://github.com/FraiseHQ/fraise/compare/python/v0.4.0...python/v0.4.1) (2026-11-26)


### Maintenance

* publish PEP 740 attestations with the PyPI releases ([#724](https://github.com/FraiseHQ/fraise/issues/724)) ([d594bf4](https://github.com/FraiseHQ/fraise/commit/d594bf499074ae4527ea3b6fdb8c4b021123bd88))

## [0.4.0](https://github.com/FraiseHQ/fraise/compare/python/v0.3.1...python/v0.4.0) (2026-11-21)


### ⚠ BREAKING CHANGES

* add the explain prefix to recall ([#627](https://github.com/FraiseHQ/fraise/issues/627))
* add said and occurred times to facts, and the when query ([#620](https://github.com/FraiseHQ/fraise/issues/620))

### Features

* add describe recall, the shape of what a recall reaches ([#628](https://github.com/FraiseHQ/fraise/issues/628)) ([e706fc1](https://github.com/FraiseHQ/fraise/commit/e706fc17bddcec278a9bae3a75d1c5b394c184f9))
* add said and occurred times to facts, and the when query ([#620](https://github.com/FraiseHQ/fraise/issues/620)) ([cb37963](https://github.com/FraiseHQ/fraise/commit/cb37963f116b8953d412b325df82d7abcae29cba))
* add the explain prefix to recall ([#627](https://github.com/FraiseHQ/fraise/issues/627)) ([fd4287c](https://github.com/FraiseHQ/fraise/commit/fd4287cb54a1e4a9d5fa85bb778316dcc992a4c8))
* **mcp:** add the python mcp server with client-side embeddings ([#594](https://github.com/FraiseHQ/fraise/issues/594)) ([c9dd475](https://github.com/FraiseHQ/fraise/commit/c9dd47502083328b28bf1cbbfb30b5372e9983cd))

## [0.3.1](https://github.com/FraiseHQ/fraise/compare/python/v0.3.0...python/v0.3.1) (2026-11-05)


### Bug fixes

* score each channel against the recall's pool ([#580](https://github.com/FraiseHQ/fraise/issues/580)) ([7cd4de6](https://github.com/FraiseHQ/fraise/commit/7cd4de65232acec14639be1785f8448be651ffac))

## [0.3.0](https://github.com/FraiseHQ/fraise/compare/python/v0.2.0...python/v0.3.0) (2026-10-25)


### Features

* assert and log the relevance model at startup ([#516](https://github.com/FraiseHQ/fraise/issues/516)) ([9932dc1](https://github.com/FraiseHQ/fraise/commit/9932dc11dd3d2ff7563b31a58adc56ce1038bb62))


### Bug fixes

* named anchors transmit excess instead of filtering ([#574](https://github.com/FraiseHQ/fraise/issues/574)) ([1de4270](https://github.com/FraiseHQ/fraise/commit/1de42700ecb60da98b2b898aaf39aae0cb214724))
* simplify comments and fix the mismatches they hid ([#555](https://github.com/FraiseHQ/fraise/issues/555)) ([868aeeb](https://github.com/FraiseHQ/fraise/commit/868aeebbc5ae5714c564ee8d9f8bbfd216742b1a))

## [0.2.0](https://github.com/FraiseHQ/fraise/compare/python/v0.1.1...python/v0.2.0) (2026-10-11)


### ⚠ BREAKING CHANGES

* **python:** extract anchors in the graph's context ([#531](https://github.com/FraiseHQ/fraise/issues/531))

### Features

* **python:** extract anchors in the graph's context ([#531](https://github.com/FraiseHQ/fraise/issues/531)) ([5787fcd](https://github.com/FraiseHQ/fraise/commit/5787fcd63718c0b12d275dbed158acf45c066ae2))

## [0.1.1](https://github.com/FraiseHQ/fraise/compare/python/v0.1.0...python/v0.1.1) (2026-10-04)


### Maintenance

* **python:** add client.stats() for GET /api/v1/stats ([#481](https://github.com/FraiseHQ/fraise/issues/481)) ([2729971](https://github.com/FraiseHQ/fraise/commit/272997138d8bc82970b777dd7920471835a398c9))

## [0.1.0](https://github.com/FraiseHQ/fraise/compare/python/v0.1.0-rc.2...python/v0.1.0) (2026-10-04)


### ⚠ BREAKING CHANGES

* tighten comments and docs, stop re-exporting SDK providers ([#437](https://github.com/FraiseHQ/fraise/issues/437))
* tighten the query grammar to letters-and-digits words ([#396](https://github.com/FraiseHQ/fraise/issues/396))

### Features

* **python:** add an anchor extractor to the client ([#415](https://github.com/FraiseHQ/fraise/issues/415)) ([a351544](https://github.com/FraiseHQ/fraise/commit/a351544af109ddce29b854f8991ee7183908d332))
* **python:** add explain() to the client ([#414](https://github.com/FraiseHQ/fraise/issues/414)) ([4c567dd](https://github.com/FraiseHQ/fraise/commit/4c567dd21efb3ae37e401438a198c116a7c77047))
* tighten the query grammar to letters-and-digits words ([#396](https://github.com/FraiseHQ/fraise/issues/396)) ([db7861d](https://github.com/FraiseHQ/fraise/commit/db7861d3309ca5838ccc7df91b813d294b1103db))


### Maintenance

* improve documentation (fix typos and incorrect statements) ([#362](https://github.com/FraiseHQ/fraise/issues/362)) ([14d8491](https://github.com/FraiseHQ/fraise/commit/14d84913dc058110355dee8fb76361863ce72323))
* **main:** release 0.3.0 ([#413](https://github.com/FraiseHQ/fraise/issues/413)) ([0c6512a](https://github.com/FraiseHQ/fraise/commit/0c6512a3ad66f0d65c7dc1f90ac95f9e9c13fb5e))
* reserve keywords `describe`, `explain` , `forget` and `update` ([#438](https://github.com/FraiseHQ/fraise/issues/438)) ([cfb4f3f](https://github.com/FraiseHQ/fraise/commit/cfb4f3f1ba829881c566ba0b9b73c29f8a2ff4de))
* tighten comments and docs, stop re-exporting SDK providers ([#437](https://github.com/FraiseHQ/fraise/issues/437)) ([0f4bb17](https://github.com/FraiseHQ/fraise/commit/0f4bb170eaa00dd1f037d7836854b11dad9742ab))

## [0.1.0-rc.2](https://github.com/FraiseHQ/fraise/compare/python/v0.1.0-rc.1...python/v0.1.0-rc.2) (2026-09-24)


### ⚠ BREAKING CHANGES

* give writes and empty graphs their own responses ([#348](https://github.com/FraiseHQ/fraise/issues/348))

### Features

* give writes and empty graphs their own responses ([#348](https://github.com/FraiseHQ/fraise/issues/348)) ([6467184](https://github.com/FraiseHQ/fraise/commit/6467184326ac65b7dfddfa65914a7db10f3c1cda))


### Maintenance

* **main:** release 0.2.0 ([#294](https://github.com/FraiseHQ/fraise/issues/294)) ([ea990fc](https://github.com/FraiseHQ/fraise/commit/ea990fcabbfd8d5848b178d5e70b6ba93bfdd7f9))

## [0.1.0-rc.1](https://github.com/FraiseHQ/fraise/compare/python/v0.1.0-beta.5...python/v0.1.0-rc.1) (2026-09-07)


### Bug fixes

* **python:** reject a bare string where a sequence is wanted ([#290](https://github.com/FraiseHQ/fraise/issues/290)) ([caf046e](https://github.com/FraiseHQ/fraise/commit/caf046e46f35ab71586c8199d80dd6b67b17ae94))

## [0.1.0-beta.5](https://github.com/FraiseHQ/fraise/compare/python/v0.1.0-beta.4...python/v0.1.0-beta.5) (2026-09-06)


### ⚠ BREAKING CHANGES

* support anchored only and unanchored recalls ([#262](https://github.com/FraiseHQ/fraise/issues/262))

### Features

* add fraise mcp bridge ([#250](https://github.com/FraiseHQ/fraise/issues/250)) ([40695d2](https://github.com/FraiseHQ/fraise/commit/40695d28bbc189fdb9d725cbc6aec3c20ea227fc))
* support anchored only and unanchored recalls ([#262](https://github.com/FraiseHQ/fraise/issues/262)) ([5db8999](https://github.com/FraiseHQ/fraise/commit/5db89992325232ff0d9bc9f02973c7f2acaf8910))


### Maintenance

* update depth to new semantics in SDK ([#285](https://github.com/FraiseHQ/fraise/issues/285)) ([49ad10a](https://github.com/FraiseHQ/fraise/commit/49ad10a0a577952af22466ada94ae5b3753e5bea))
* update documentation ([#280](https://github.com/FraiseHQ/fraise/issues/280)) ([09b1c29](https://github.com/FraiseHQ/fraise/commit/09b1c29bd648855522b408cb21c30ff83ad17a29))
* update SDK dependencies ([#247](https://github.com/FraiseHQ/fraise/issues/247)) ([0401c2e](https://github.com/FraiseHQ/fraise/commit/0401c2e7b38d5a3b1f2719284e04d978f58e64bb))

## [0.1.0-beta.4](https://github.com/FraiseHQ/fraise/compare/python/v0.1.0-beta.3...python/v0.1.0-beta.4) (2026-08-25)


### Maintenance

* transfer repo from RonsenbergVI to FraiseHQ org ([#223](https://github.com/FraiseHQ/fraise/issues/223)) ([83600ad](https://github.com/FraiseHQ/fraise/commit/83600ad381a28ec629bc2cc54f58ccc32a87cbb9))

## [0.1.0-beta.3](https://github.com/RonsenbergVI/fraise/compare/python/v0.1.0-beta.2...python/v0.1.0-beta.3) (2026-08-23)


### ⚠ BREAKING CHANGES

* actionable fql errors and anchor-seeded recall ([#218](https://github.com/RonsenbergVI/fraise/issues/218))

### Bug fixes

* actionable fql errors and anchor-seeded recall ([#218](https://github.com/RonsenbergVI/fraise/issues/218)) ([31af72a](https://github.com/RonsenbergVI/fraise/commit/31af72ac1f3f0b15f21f5fb337f15e337a0094ec))

## [0.1.0-beta.2](https://github.com/RonsenbergVI/fraise/compare/python/v0.1.0-beta.1...python/v0.1.0-beta.2) (2026-08-22)


### Features

* add depth parameter ([#200](https://github.com/RonsenbergVI/fraise/issues/200)) ([3dab727](https://github.com/RonsenbergVI/fraise/commit/3dab727ba98ffea894bfd8b23d93c504d975cfe9))

## [0.1.0-beta.1](https://github.com/RonsenbergVI/fraise/compare/python/v0.1.0-alpha.1...python/v0.1.0-beta.1) (2026-08-15)


### Bug fixes

* improve query parsing special characters ([#189](https://github.com/RonsenbergVI/fraise/issues/189)) ([b658867](https://github.com/RonsenbergVI/fraise/commit/b658867c0162722dca592debb8450b3f3625dd6f))


### Performance

* server performance improvements ([#194](https://github.com/RonsenbergVI/fraise/issues/194)) ([affd9ac](https://github.com/RonsenbergVI/fraise/commit/affd9acf50a0c88134ffcd21f446207ac8d2fd37))


### Maintenance

* query parser improvements ([#195](https://github.com/RonsenbergVI/fraise/issues/195)) ([1c2760b](https://github.com/RonsenbergVI/fraise/commit/1c2760bd85d7cf087d65c46ff4a2f1f5a53c1c33))

## [0.1.0-alpha.1](https://github.com/RonsenbergVI/fraise/compare/python/v0.1.0-alpha.0...python/v0.1.0-alpha.1) (2026-08-09)


### Features

* add python SDK ([#84](https://github.com/RonsenbergVI/fraise/issues/84)) ([3509036](https://github.com/RonsenbergVI/fraise/commit/35090360620d28321cbc004cd58ce1fe0536d148))


### Maintenance

* improve python SDK ([#135](https://github.com/RonsenbergVI/fraise/issues/135)) ([8a9e32e](https://github.com/RonsenbergVI/fraise/commit/8a9e32e37f06a58ae8ed435bee7d412fec5b089c))
* repository hygiene ([#119](https://github.com/RonsenbergVI/fraise/issues/119)) ([06aed0c](https://github.com/RonsenbergVI/fraise/commit/06aed0c5af69b42e16bd738e029f825002f7c828))
* supply-chain hardening (OpenSSF Scorecard) ([#131](https://github.com/RonsenbergVI/fraise/issues/131)) ([75fe9fd](https://github.com/RonsenbergVI/fraise/commit/75fe9fd1efd7f4fb0616b26a0027fdffdc636d2d))
* update release config ([#132](https://github.com/RonsenbergVI/fraise/issues/132)) ([9948f0c](https://github.com/RonsenbergVI/fraise/commit/9948f0c528ddd01f25cdbd22f8b1e48035b3baaf))
