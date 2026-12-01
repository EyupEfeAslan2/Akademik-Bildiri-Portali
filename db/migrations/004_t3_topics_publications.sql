-- 004 (T3): topics, expertise, publications (DBLP), review criteria --
CREATE TABLE core.topic (
    topic_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE,
    acronym text
);

--INSERT INTO core.topic (topic_id, name, acronym)
--VALUES ('Machine Learning', 'ML');--

CREATE TABLE core.reviewer_topic (
    person_id bigint NOT NULL REFERENCES core.person,
    topic_id bigint NOT NULL REFERENCES core.topic,
    PRIMARY KEY (person_id, topic_id)
);

CREATE TABLE core.submission_topic (
    submission_id bigint NOT NULL REFERENCES core.submission,
    topic_id bigint NOT NULL REFERENCES core.topic,
    PRIMARY KEY (submission_id, topic_id)
);

CREATE TABLE core.publication(
    publication_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY Key,
    title          text NOT NULL,
    year           smallint NOT NULL,
    source         text
);

CREATE TABLE core.publication_author (
    publication_id bigint NOT NULL REFERENCES core.publication,
    person_id bigint NOT NULL REFERENCES core.person,
    PRIMARY KEY (publication_id, person_id)
);

CREATE TABLE core.criterion (
    criterion_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conference_id bigint NOT NULL REFERENCES core.conference,
    name text NOT NULL,
    min_score smallint NOT NULL,
    max_score smallint NOT NULL,
    CHECK (min_score < max_score),
    UNIQUE (conference_id, name)
);