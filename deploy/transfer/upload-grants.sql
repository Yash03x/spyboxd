-- Run as the app schema owner, only on the prepared production database.
-- The local login has no password, privileges by inheritance, or admin roles.
-- Create it separately as a PostgreSQL administrator:
-- CREATE ROLE "spyboxd-upload" LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE;
BEGIN;
GRANT USAGE ON SCHEMA public TO "spyboxd-upload";
GRANT SELECT, UPDATE ON public.profiles, public.profile_feed_states TO "spyboxd-upload";
GRANT SELECT, INSERT, UPDATE ON
    public.profile_syncs, public.sync_datasets, public.movies, public.profile_films,
    public.watch_events, public.watchlist_items, public.movie_lists, public.movie_list_items,
    public.profile_follow_edges, public.member_content_likes,
    public.profile_data_changes, public.system_metrics
TO "spyboxd-upload";
GRANT SELECT, INSERT, UPDATE, DELETE ON
    public.ratings, public.reviews, public.profile_favorite_movies
TO "spyboxd-upload";
GRANT USAGE ON SEQUENCE
    public.profile_syncs_id_seq, public.sync_datasets_id_seq, public.movies_id_seq,
    public.profile_films_id_seq, public.watch_events_id_seq, public.watchlist_items_id_seq,
    public.movie_lists_id_seq, public.movie_list_items_id_seq,
    public.profile_follow_edges_id_seq, public.member_content_likes_id_seq,
    public.profile_data_changes_id_seq, public.system_metrics_id_seq, public.ratings_id_seq,
    public.reviews_id_seq, public.profile_favorite_movies_id_seq
TO "spyboxd-upload";
COMMIT;
