import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    Check, Clipboard, Database, Eye, EyeOff, ExternalLink, KeyRound,
    Plus, RefreshCw, ShieldCheck, Trash2,
} from 'lucide-react';
import PageLayout from '../layouts/PageLayout';
import Modal from '@/components/Modal';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
    Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import { useConfirm } from '../hooks/useConfirm';
import api from '../services/api';
import './HostingDatabases.scss';

const DB_NAME_RE = /^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$/;

const HostingDatabases = () => {
    const navigate = useNavigate();
    const { confirm } = useConfirm();
    const [databases, setDatabases] = useState([]);
    const [sites, setSites] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [notice, setNotice] = useState('');
    const [modalOpen, setModalOpen] = useState(false);
    const [name, setName] = useState('');
    const [siteId, setSiteId] = useState('');
    const [engine, setEngine] = useState('mysql');
    const [creating, setCreating] = useState(false);
    const [createError, setCreateError] = useState('');
    const [credentials, setCredentials] = useState(null);
    const [credentialVisible, setCredentialVisible] = useState(false);
    const [credentialLoading, setCredentialLoading] = useState(false);
    const [busyDatabaseId, setBusyDatabaseId] = useState(null);

    const load = useCallback(async () => {
        setLoading(true);
        setError('');
        try {
            const [dbData, siteData] = await Promise.all([
                api.getHostingDatabases(),
                api.getHostingSites(),
            ]);
            setDatabases(dbData.databases || []);
            setSites(siteData.sites || []);
            if (!siteId && siteData.sites?.length) setSiteId(String(siteData.sites[0].id));
        } catch (err) {
            setError(err?.message || "Couldn't load your databases.");
        } finally {
            setLoading(false);
        }
    }, [siteId]);

    useEffect(() => {
        load();
    }, [load]);

    const validName = DB_NAME_RE.test(name.trim().toLowerCase());

    const openCreate = () => {
        setName('');
        setEngine('mysql');
        setCreateError('');
        setNotice('');
        if (sites.length) setSiteId(String(sites[0].id));
        setModalOpen(true);
    };

    const handleCreate = async (event) => {
        event.preventDefault();
        if (!validName || !siteId || creating) return;
        setCreating(true);
        setCreateError('');
        setCredentials(null);
        setCredentialVisible(false);
        try {
            const result = await api.createHostingDatabase({
                name: name.trim().toLowerCase(),
                site_id: Number(siteId),
                engine,
            });
            setCredentials({
                ...result.credentials,
                engine: result.database?.engine,
                site_name: result.database?.site_name,
                database_name: result.database?.name,
            });
            setCredentialVisible(true);
            setModalOpen(false);
            setNotice('Database created. Save the credentials somewhere secure.');
            await load();
        } catch (err) {
            setCreateError(err?.message || "Couldn't create the database.");
        } finally {
            setCreating(false);
        }
    };

    const revealCredentials = async (database) => {
        setCredentialLoading(true);
        setNotice('');
        try {
            const result = await api.revealHostingDatabaseCredentials(database.id);
            setCredentials({
                ...result,
                engine: database.engine,
                site_name: database.site_name,
                database_name: database.name,
            });
            setCredentialVisible(true);
        } catch (err) {
            setNotice(err?.message || "Couldn't retrieve database credentials.");
        } finally {
            setCredentialLoading(false);
        }
    };

    const copyCredentials = async () => {
        if (!credentials) return;
        const text = [
            `Engine: ${credentials.engine || ''}`,
            `Host: ${credentials.host}`,
            `Port: ${credentials.port || ''}`,
            `Database: ${credentials.database}`,
            `Username: ${credentials.username}`,
            `Password: ${credentials.password}`,
        ].filter(Boolean).join('\n');
        try {
            await navigator.clipboard.writeText(text);
            setNotice('Database credentials copied.');
        } catch {
            setNotice('Clipboard access was blocked. Select and copy the credentials manually.');
        }
    };

    const deleteDatabase = async (database) => {
        const approved = await confirm({
            title: 'Delete database?',
            message: `This permanently deletes "${database.name}" and its dedicated database user. This cannot be undone.`,
            confirmText: 'Delete database',
            variant: 'danger',
        });
        if (!approved) return;
        setBusyDatabaseId(database.id);
        setNotice('');
        try {
            await api.deleteHostingDatabase(database.id);
            if (credentials?.database_name === database.name) {
                setCredentials(null);
                setCredentialVisible(false);
            }
            setNotice(`Database "${database.name}" deleted.`);
            await load();
        } catch (err) {
            setNotice(err?.message || `Couldn't delete "${database.name}".`);
        } finally {
            setBusyDatabaseId(null);
        }
    };

    const meta = useMemo(() => (
        <span className="hosting-databases__count">
            {databases.length} {databases.length === 1 ? 'database' : 'databases'}
        </span>
    ), [databases.length]);

    return (
        <PageLayout
            icon={<Database size={18} />}
            title="Databases"
            meta={meta}
            actions={(
                <>
                    <Button variant="outline" size="sm" onClick={load} disabled={loading} aria-label="Refresh databases">
                        <RefreshCw size={15} className={loading ? 'hosting-databases__spin' : ''} />
                    </Button>
                    <Button size="sm" onClick={openCreate} disabled={!sites.length}>
                        <Plus size={15} /> New database
                    </Button>
                </>
            )}
            contentClassName="hosting-databases__page"
        >
            <div className="hosting-databases">
                <header className="hosting-databases__intro">
                    <div>
                        <p className="hosting-databases__eyebrow">DATABASES</p>
                        <h2>Your database instances</h2>
                        <p>Each database gets its own login, scoped to that database. Server administrator credentials are never shown here.</p>
                    </div>
                </header>

                {notice && <div className="hosting-databases__notice" role="status">{notice}</div>}
                {error && <div className="hosting-databases__error" role="alert">{error}</div>}

                {credentials && (
                    <section className="hosting-db-credentials" aria-label="Database credentials">
                        <div className="hosting-db-credentials__header">
                            <div className="hosting-db-credentials__icon"><KeyRound size={17} /></div>
                            <div>
                                <h3>Database credentials</h3>
                                <p>{credentials.database_name || credentials.database} {credentials.site_name ? `· ${credentials.site_name}` : ''}</p>
                            </div>
                            <div className="hosting-db-credentials__actions">
                                <Button size="sm" variant="outline" onClick={copyCredentials}>
                                    <Clipboard size={14} /> Copy
                                </Button>
                                <Button size="sm" variant="ghost" onClick={() => setCredentials(null)} aria-label="Close credentials">
                                    Close
                                </Button>
                            </div>
                        </div>
                        <div className="hosting-db-credentials__grid">
                            <div><span>Host</span><code>{credentials.host}</code></div>
                            <div><span>Port</span><code>{credentials.port || 'Default'}</code></div>
                            <div><span>Database</span><code>{credentials.database}</code></div>
                            <div><span>Username</span><code>{credentials.username}</code></div>
                            <div className="hosting-db-credentials__password">
                                <span>Password</span>
                                <code>{credentialVisible ? credentials.password : '••••••••••••••••'}</code>
                                <Button variant="ghost" size="sm" onClick={() => setCredentialVisible((visible) => !visible)}>
                                    {credentialVisible ? <EyeOff size={14} /> : <Eye size={14} />}
                                    {credentialVisible ? 'Hide' : 'Show'}
                                </Button>
                            </div>
                        </div>
                        <p className="hosting-db-credentials__warning">
                            <ShieldCheck size={14} /> Store this password safely. Revealing it is recorded in the account audit log.
                        </p>
                    </section>
                )}

                {loading ? (
                    <div className="hosting-databases__empty">Loading databases…</div>
                ) : !sites.length ? (
                    <div className="hosting-databases__empty">
                        <div className="hosting-databases__empty-icon"><Database size={22} /></div>
                        <h3>Create a website first</h3>
                        <p>Databases are attached to a website so you can keep each site's credentials and resources separate.</p>
                        <Button onClick={() => navigate('/hosting')}>Open Websites <ExternalLink size={14} /></Button>
                    </div>
                ) : !databases.length ? (
                    <div className="hosting-databases__empty">
                        <div className="hosting-databases__empty-icon"><Database size={22} /></div>
                        <h3>No databases yet</h3>
                        <p>Create a MySQL or PostgreSQL database for one of your websites.</p>
                        <Button onClick={openCreate}><Plus size={15} /> Create database</Button>
                    </div>
                ) : (
                    <div className="hosting-databases__list">
                        {databases.map((database) => (
                            <article className="hosting-db-row" key={database.id}>
                                <div className="hosting-db-row__identity">
                                    <span className="hosting-db-row__icon"><Database size={17} /></span>
                                    <div>
                                        <h3>{database.name}</h3>
                                        <span>{database.site_name || 'Website'} · {database.engine === 'mysql' ? 'MySQL' : 'PostgreSQL'}</span>
                                    </div>
                                </div>
                                <div className="hosting-db-row__access">
                                    <span>{database.username}</span>
                                    <small>{database.host}</small>
                                </div>
                                <div className="hosting-db-row__actions">
                                    <Button
                                        size="sm"
                                        variant="outline"
                                        onClick={() => revealCredentials(database)}
                                        disabled={credentialLoading}
                                    >
                                        <KeyRound size={14} /> Reveal credentials
                                    </Button>
                                    <Button
                                        size="sm"
                                        variant="ghost"
                                        className="hosting-db-row__delete"
                                        onClick={() => deleteDatabase(database)}
                                        disabled={busyDatabaseId !== null}
                                        aria-busy={busyDatabaseId === database.id}
                                    >
                                        <Trash2 size={14} /> Delete
                                    </Button>
                                </div>
                            </article>
                        ))}
                    </div>
                )}
            </div>

            <Modal open={modalOpen} onClose={() => !creating && setModalOpen(false)} title="Create database" size="md">
                <form onSubmit={handleCreate}>
                    <div className="modal-body hosting-databases__form">
                        {createError && <div className="hosting-databases__error" role="alert">{createError}</div>}
                        <div className="form-group">
                            <Label htmlFor="hosting-db-name">Database name</Label>
                            <Input
                                id="hosting-db-name"
                                value={name}
                                onChange={(event) => setName(event.target.value.toLowerCase())}
                                placeholder="main"
                                autoComplete="off"
                                required
                            />
                            <span className="form-help">1–32 lowercase letters, numbers, or hyphens. ServerKit adds a unique account prefix.</span>
                            {name && !validName && <span className="hosting-databases__field-error">Use lowercase letters, numbers, or hyphens; no leading or trailing hyphen.</span>}
                        </div>
                        <div className="form-group">
                            <Label htmlFor="hosting-db-site">Website</Label>
                            <Select value={siteId} onValueChange={setSiteId}>
                                <SelectTrigger id="hosting-db-site"><SelectValue placeholder="Choose a website" /></SelectTrigger>
                                <SelectContent>
                                    {sites.map((site) => (
                                        <SelectItem value={String(site.id)} key={site.id}>{site.name}</SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        </div>
                        <div className="form-group">
                            <Label htmlFor="hosting-db-engine">Database engine</Label>
                            <Select value={engine} onValueChange={setEngine}>
                                <SelectTrigger id="hosting-db-engine"><SelectValue /></SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="mysql">MySQL</SelectItem>
                                    <SelectItem value="postgresql">PostgreSQL</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                        <p className="hosting-databases__form-note">A dedicated database user will be created with privileges only for this database.</p>
                    </div>
                    <div className="modal-footer">
                        <Button type="button" variant="ghost" onClick={() => setModalOpen(false)} disabled={creating}>Cancel</Button>
                        <Button type="submit" disabled={creating || !validName || !siteId}>
                            {creating ? 'Creating…' : 'Create database'}
                        </Button>
                    </div>
                </form>
            </Modal>
        </PageLayout>
    );
};

export default HostingDatabases;
