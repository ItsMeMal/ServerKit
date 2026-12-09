import { useCallback, useEffect, useMemo, useState } from 'react';
import { ExternalLink, FileCode2, FolderOpen, Globe, Plus, RefreshCw, WandSparkles } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import PageLayout from '../layouts/PageLayout';
import Modal from '@/components/Modal';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
    Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import api from '../services/api';
import './HostingSites.scss';

const HostingSites = () => {
    const navigate = useNavigate();
    const [sites, setSites] = useState([]);
    const [phpVersions, setPhpVersions] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [modalOpen, setModalOpen] = useState(false);
    const [siteName, setSiteName] = useState('');
    const [siteType, setSiteType] = useState('php');
    const [phpVersion, setPhpVersion] = useState('');
    const [creating, setCreating] = useState(false);
    const [createError, setCreateError] = useState('');
    const [notice, setNotice] = useState('');

    const load = useCallback(async () => {
        setLoading(true);
        setError('');
        try {
            const [siteData, phpData] = await Promise.all([
                api.getHostingSites(),
                api.getHostingPhpVersions(),
            ]);
            const versions = phpData.versions || [];
            setSites(siteData.sites || []);
            setPhpVersions(versions);
            if (!phpVersion && versions.length) setPhpVersion(versions[0].version);
            if (!versions.length && siteType === 'php') setSiteType('static');
        } catch (err) {
            setError(err?.message || "Couldn't load your websites.");
        } finally {
            setLoading(false);
        }
    }, [phpVersion, siteType]);

    useEffect(() => {
        load();
    }, [load]);

    const openCreate = () => {
        setCreateError('');
        setNotice('');
        setSiteName('');
        setSiteType(phpVersions.length ? 'php' : 'static');
        setPhpVersion(phpVersions[0]?.version || '');
        setModalOpen(true);
    };

    const canCreatePhp = phpVersions.length > 0;
    const normalizedName = siteName.trim().toLowerCase();
    const validName = /^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$/.test(normalizedName);

    const handleCreate = async (event) => {
        event.preventDefault();
        if (!validName || creating) return;
        setCreating(true);
        setCreateError('');
        try {
            const result = await api.createHostingSite({
                name: normalizedName,
                type: siteType,
                ...(siteType === 'php' ? { php_version: phpVersion } : {}),
            });
            setModalOpen(false);
            setNotice(result.publication?.warning
                ? `Website created, but publishing needs attention: ${result.publication.warning}`
                : 'Website created and published.');
            await load();
        } catch (err) {
            setCreateError(err?.message || "Couldn't create the website.");
        } finally {
            setCreating(false);
        }
    };

    const openFileManager = (site) => {
        navigate(`/files?path=${encodeURIComponent(site.document_root)}`);
    };

    const handleRepublish = async (site) => {
        setNotice('');
        try {
            await api.publishHostingSite(site.id);
            setNotice(`${site.name} was published.`);
            await load();
        } catch (err) {
            setNotice(err?.message || `Couldn't publish ${site.name}.`);
        }
    };

    const contentMeta = useMemo(() => (
        <span className="hosting-sites__count">{sites.length} {sites.length === 1 ? 'website' : 'websites'}</span>
    ), [sites.length]);

    return (
        <PageLayout
            icon={<Globe size={18} />}
            title="Websites"
            meta={contentMeta}
            actions={(
                <>
                    <Button variant="outline" size="sm" onClick={load} disabled={loading} aria-label="Refresh websites">
                        <RefreshCw size={15} className={loading ? 'hosting-sites__spin' : ''} />
                    </Button>
                    <Button size="sm" onClick={openCreate}>
                        <Plus size={15} /> New website
                    </Button>
                </>
            )}
            contentClassName="hosting-sites__page"
        >
            <div className="hosting-sites">
                <header className="hosting-sites__intro">
                    <div>
                        <p className="hosting-sites__eyebrow">SHARED HOSTING</p>
                        <h2>Your websites</h2>
                        <p>Manage your website roots and open their files. Each site stays inside your hosting account.</p>
                    </div>
                </header>

                {notice && <div className="hosting-sites__notice" role="status">{notice}</div>}
                {error && <div className="hosting-sites__error" role="alert">{error}</div>}

                {loading ? (
                    <div className="hosting-sites__empty">Loading websites…</div>
                ) : sites.length === 0 ? (
                    <div className="hosting-sites__empty">
                        <div className="hosting-sites__empty-icon"><Globe size={22} /></div>
                        <h3>No websites yet</h3>
                        <p>Create a PHP or static website. ServerKit will prepare its document root and managed subdomain.</p>
                        <Button onClick={openCreate}><Plus size={15} /> Create your first website</Button>
                    </div>
                ) : (
                    <div className="hosting-sites__list">
                        {sites.map((site) => (
                            <article className="hosting-site" key={site.id}>
                                <div className="hosting-site__identity">
                                    <span className="hosting-site__glyph">
                                        <FileCode2 size={18} />
                                    </span>
                                    <div className="hosting-site__name-block">
                                        <h3>{site.name}</h3>
                                        <span className="hosting-site__root">{site.document_root}</span>
                                    </div>
                                </div>
                                <div className="hosting-site__details">
                                    <span className="hosting-site__type">{site.type === 'php' ? `PHP ${site.php_version || ''}` : 'Static site'}</span>
                                    <span className="hosting-site__domain">
                                        {site.url ? (
                                            <a href={site.url} target="_blank" rel="noreferrer">
                                                {site.domains?.[0]?.name || site.url} <ExternalLink size={12} />
                                            </a>
                                        ) : 'No domain published'}
                                    </span>
                                    <span className="hosting-site__status">{site.status}</span>
                                </div>
                                <div className="hosting-site__actions">
                                    <Button variant="outline" size="sm" onClick={() => openFileManager(site)}>
                                        <FolderOpen size={14} /> Files
                                    </Button>
                                    <Button variant="ghost" size="sm" onClick={() => handleRepublish(site)}>
                                        <WandSparkles size={14} /> Republish
                                    </Button>
                                </div>
                            </article>
                        ))}
                    </div>
                )}
            </div>

            <Modal open={modalOpen} onClose={() => !creating && setModalOpen(false)} title="Create website" size="md">
                <form onSubmit={handleCreate}>
                    <div className="modal-body hosting-sites__form">
                        {createError && <div className="hosting-sites__error" role="alert">{createError}</div>}
                        <div className="form-group">
                            <Label htmlFor="hosting-site-name">Website name</Label>
                            <Input
                                id="hosting-site-name"
                                value={siteName}
                                onChange={(event) => setSiteName(event.target.value.toLowerCase())}
                                placeholder="my-website"
                                autoComplete="off"
                                required
                            />
                            <span className="form-help">Use lowercase letters, numbers, or hyphens. This becomes your site folder and subdomain label.</span>
                            {siteName && !validName && (
                                <span className="hosting-sites__field-error">Use 1–32 lowercase letters, numbers, or hyphens; no leading or trailing hyphen.</span>
                            )}
                        </div>
                        <div className="form-group">
                            <Label htmlFor="hosting-site-type">Website type</Label>
                            <Select value={siteType} onValueChange={setSiteType}>
                                <SelectTrigger id="hosting-site-type"><SelectValue /></SelectTrigger>
                                <SelectContent>
                                    <SelectItem value="php" disabled={!canCreatePhp}>PHP website</SelectItem>
                                    <SelectItem value="static">Static HTML/CSS/JS</SelectItem>
                                </SelectContent>
                            </Select>
                        </div>
                        {siteType === 'php' && (
                            <div className="form-group">
                                <Label htmlFor="hosting-php-version">PHP version</Label>
                                <Select value={phpVersion} onValueChange={setPhpVersion}>
                                    <SelectTrigger id="hosting-php-version"><SelectValue placeholder="Choose PHP version" /></SelectTrigger>
                                    <SelectContent>
                                        {phpVersions.map((version) => (
                                            <SelectItem value={version.version} key={version.version}>PHP {version.version}</SelectItem>
                                        ))}
                                    </SelectContent>
                                </Select>
                            </div>
                        )}
                        <p className="hosting-sites__form-note">
                            ServerKit creates the document root under <code>public_html</code> and assigns a managed subdomain. Custom domains and DNS verification are separate steps.
                        </p>
                    </div>
                    <div className="modal-footer">
                        <Button type="button" variant="ghost" onClick={() => setModalOpen(false)} disabled={creating}>Cancel</Button>
                        <Button type="submit" disabled={creating || !validName || (siteType === 'php' && !phpVersion)}>
                            {creating ? 'Creating…' : 'Create website'}
                        </Button>
                    </div>
                </form>
            </Modal>
        </PageLayout>
    );
};

export default HostingSites;
