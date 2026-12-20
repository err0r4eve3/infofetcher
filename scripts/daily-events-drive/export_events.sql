\set QUIET on
\pset tuples_only on
\pset format unaligned
WITH recent AS (
  SELECT sc.id, sc.representative_title
  FROM story_clusters sc
  WHERE COALESCE(sc.last_published_at, sc.updated_at) >= now() - interval '24 hours'
),
vis AS (
  SELECT a.id, a.story_id, a.title, a.url, COALESCE(a.published_at, a.fetched_at) AS ts,
         f.title AS source, a.quality_score,
         lower(regexp_replace(COALESCE(substring(COALESCE(NULLIF(f.site_url,''), f.feed_url) from '^[a-zA-Z][a-zA-Z0-9+.-]*://([^/:?#]+)'), f.feed_url), '^www[.]', '')) AS family,
         LEFT(COALESCE(NULLIF(a.extracted_content,''), a.content), 1500) AS body,
         s.summary
  FROM recent r
  JOIN articles a ON a.story_id = r.id
  JOIN feeds f ON f.id = a.feed_id
  LEFT JOIN source_feedback sf ON sf.feed_id = f.id
  LEFT JOIN summaries s ON s.article_id = a.id AND s.status = 'done'
  WHERE COALESCE(sf.muted, false) = false
    AND COALESCE(a.published_at, a.fetched_at) >= now() - interval '24 hours'
)
SELECT json_build_object(
  'id', r.id, 'title', r.representative_title,
  'assessment', (SELECT json_build_object('headline', ea.headline, 'section', ea.section, 'summary', ea.summary, 'score', ea.score, 'reason', ea.reason)
                 FROM event_assessments ea WHERE ea.story_id = r.id AND ea.status='done'),
  'articles', json_agg(json_build_object('title', v.title, 'url', v.url, 'ts', v.ts, 'source', v.source, 'family', v.family, 'q', v.quality_score, 'body', v.body, 'summary', v.summary) ORDER BY v.quality_score DESC, v.ts DESC)
)
FROM recent r JOIN vis v ON v.story_id = r.id
GROUP BY r.id, r.representative_title;
