import { useCallback, useEffect, useMemo, useState } from 'react';
import {
    ExternalLink, FileCode2, FolderOpen, Globe, Plus, RefreshCw,
    ShieldCheck, Trash2, WandSparkles,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';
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
import './HostingSites.scss';

const HostingSites = () => {
    const navigate = useNavigate();
    const { confirm } = useConfirm();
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

    const [domainModalOpen, setDomainModalOpen] = useState(false);
    const [domainSite, setDomainSite] = useState(null);
    const [domainName, setDomainName] = useState('');
    const [domainError, setDomainError] = useState('');
    const [addingDomain, setAddingDomain] = useState(false);

    const [sslModalOpen, setSslModalOpen] = useState(false);
    const [sslSite, setSslSite] = useState(null);
    const [sslDomain, setSslDomain] = useState(null);
    const [sslEmail, setSslEmail] = useState('');
    const [sslError, setSslError] = useState('');
    const [enablingSsl, setEnablingSsl] = useState(false);
    const [domainActionId, setDomainActionId] = useState(null);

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
    const normalizedDomain = domainName.trim().toLowerCase().replace(/^https?:\/\//, '').split('/')[0];
    const validDomain = /^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$/.test(normalizedDomain)
        && normalizedDomain.includes('.')
        && !normalizedDomain.includes('..')
        && normalizedDomain.split('.').every((part) => part.length > 0 && part.length <= 63);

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
            const result = await api.publishHostingSite(site.id);
            setNotice(result.warning
                ? `${site.name}: ${result.warning}`
                : `${site.name} was published.`);
            await load();
        } catch (err) {
            setNotice(err?.message || `Couldn't publish ${site.name}.`);
        }
    };

    const openDomainModal = (site) => {
        setDomainSite(site);
        setDomainName('');
        setDomainError('');
        setNotice('');
        setDomainModalOpen(true);
    };

    const handleAddDomain = async (event) => {
        event.preventDefault();
        if (!domainSite || !validDomain || addingDomain) return;
        setAddingDomain(true);
        setDomainError('');
        try {
            const result = await api.createHostingDomain(domainSite.id, { name: normalizedDomain });
            const record = result.dns_record;
            setDomainModalOpen(false);
            setNotice(record?.value
                ? `Domain added. At your DNS provider, create an A record: ${record.name} → ${record.value}.`
                : (result.warning || 'Domain added. Point its DNS A record to this server.'));
            await load();
        } catch (err) {
            setDomainError(err?.message || "Couldn't add this domain.");
        } finally {
            setAddingDomain(false);
        }
    };

    const openSslModal = (site, domain) => {
        setSslSite(site);
        setSslDomain(domain);
        setSslEmail('');
        setSslError('');
        setSslModalOpen(true);
    };

    const handleEnableSsl = async (event) => {
        event.preventDefault();
        if (!sslSite || !sslDomain || enablingSsl) return;
        setEnablingSsl(true);
        setSslError('');
        try {
            const result = await api.enableHostingDomainSsl(
                sslSite.id,
                sslDomain.id,
                sslEmail.trim() ? { email: sslEmail.trim() } : {},
            );
            setSslModalOpen(false);
            setNotice(result.message || `SSL enabled for ${sslDomain.name}.`);
            await load();
        } catch (err) {
            setSslError(err?.message || "Couldn't issue the SSL certificate. Confirm DNS points to this server.");
        } finally {
            setEnablingSsl(false);
        }
    };

    const handleDisableSsl = async (site, domain) => {
        const approved = await confirm({
            title: 'Disable SSL?',
            message: `HTTPS will be disabled for ${domain.name}. Visitors will need to use HTTP until SSL is enabled again.`,
            confirmText: 'Disable SSL',
            variant: 'danger',
        });
        if (!approved) return;
        setDomainActionId(domain.id);
        try {
            const result = await api.disableHostingDomainSsl(site.id, domain.id);
            setNotice(result.warning || `SSL disabled for ${domain.name}.`);
            await load();
        } catch (err) {
            setNotice(err?.message || `Couldn't disable SSL for ${domain.name}.`);
        } finally {
            setDomainActionId(null);
        }
    };

    const handleDeleteDomain = async (site, domain) => {
        if (domain.is_primary) return;
        const approved = await confirm({
            title: 'Remove domain?',
            message: `Remove ${domain.name} from ${site.name}? Its DNS record at your provider will not be changed.`,
            confirmText: 'Remove domain',
            variant: 'danger',
        });
        if (!approved) return;
        setDomainActionId(domain.id);
        try {
            const result = await api.deleteHostingDomain(site.id, domain.id);
            setNotice(result.warning || `${domain.name} was removed.`);
            await load();
        } catch (err) {
            setNotice(err?.message || `Couldn't remove ${domain.name}.`);
        } finally {
            setDomainActionId(null);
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
                        <p>Manage website files, custom domains and SSL. Every document root stays inside your hosting account.</p>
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
                                    <span className="hosting-site__status">{site.status}</span>
                                    <div className="hosting-site__domains">
                                        {(site.domains || []).map((domain) => {
                                            const effectiveSsl = domain.effective_ssl ?? domain.ssl_enabled;
                                            const href = `${effectiveSsl ? 'https' : 'http'}://${domain.name}`;
                                            return (
                                                <div className="hosting-site__domain-item" key={domain.id}>
                                                    <a href={href} target="_blank" rel="noreferrer">
                                                        {domain.name} <ExternalLink size={12} />
                                                    </a>
                                                    {domain.is_primary && <span className="hosting-site__primary">Managed</span>}
                                                    {domain.ssl_enabled && <span className="hosting-site__ssl">SSL</span>}
                                                    {!domain.ssl_enabled && domain.wildcard_ssl && <span className="hosting-site__ssl">Wildcard SSL</span>}
                                                    {!domain.is_primary && (
                                                        <Button
                                                            size="sm"
                                                            variant="ghost"
                                                            className="hosting-site__domain-remove"
                                                            onClick={() => handleDeleteDomain(site, domain)}
                                                            disabled={domainActionId !== null}
                                                            title={`Remove ${domain.name}`}
                                                        >
                                                            <Trash2 size={12} />
                                                        </Button>
                                                    )}
                                                    {domain.ssl_enabled ? (
                                                        <Button
                                                            size="sm"
                                                            variant="ghost"
                                                            onClick={() => handleDisableSsl(site, domain)}
                                                            disabled={domainActionId !== null}
                                                        >
                                                            SSL on
                                                        </Button>
                                                    ) : !domain.wildcard_ssl && (
                                                        <Button
                                                            size="sm"
                                                            variant="ghost"
                                                            onClick={() => openSslModal(site, domain)}
                                                            disabled={domainActionId !== null}
                                                        >
                                                            <ShieldCheck size={13} /> Enable SSL
                                                        </Button>
                                                    )}
                                                </div>
                                            );
                                        })}
                                    </div>
                                </div>
                                <div className="hosting-site__actions">
                                    <Button variant="outline" size="sm" onClick={() => openFileManager(site)}>
                                        <FolderOpen size={14} /> Files
                                    </Button>
                                    <Button variant="ghost" size="sm" onClick={() => openDomainModal(site)}>
                                        <Plus size={14} /> Domain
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
                            <span className="form-help">Use lowercase letters, numbers, or hyphens. This becomes your site folder and managed subdomain label.</span>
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
                            ServerKit creates the document root under <code>public_html</code>, a managed subdomain and an isolated PHP-FPM pool for PHP sites.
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

            <Modal open={domainModalOpen} onClose={() => !addingDomain && setDomainModalOpen(false)} title={`Add domain · ${domainSite?.name || ''}`} size="md">
                <form onSubmit={handleAddDomain}>
                    <div className="modal-body hosting-sites__form">
                        {domainError && <div className="hosting-sites__error" role="alert">{domainError}</div>}
                        <div className="form-group">
                            <Label htmlFor="hosting-custom-domain">Custom domain</Label>
                            <Input
                                id="hosting-custom-domain"
                                value={domainName}
                                onChange={(event) => setDomainName(event.target.value.toLowerCase())}
                                placeholder="example.com"
                                autoComplete="off"
                                required
                            />
                            <span className="form-help">Enter the hostname without a path. After adding it, create the A record shown in the confirmation message at your DNS provider.</span>
                            {domainName && !validDomain && (
                                <span className="hosting-sites__field-error">Enter a valid domain name such as example.com or shop.example.com.</span>
                            )}
                        </div>
                    </div>
                    <div className="modal-footer">
                        <Button type="button" variant="ghost" onClick={() => setDomainModalOpen(false)} disabled={addingDomain}>Cancel</Button>
                        <Button type="submit" disabled={addingDomain || !validDomain}>
                            {addingDomain ? 'Adding…' : 'Add domain'}
                        </Button>
                    </div>
                </form>
            </Modal>

            <Modal open={sslModalOpen} onClose={() => !enablingSsl && setSslModalOpen(false)} title={`Enable SSL · ${sslDomain?.name || ''}`} size="md">
                <form onSubmit={handleEnableSsl}>
                    <div className="modal-body hosting-sites__form">
                        {sslError && <div className="hosting-sites__error" role="alert">{sslError}</div>}
                        <p className="hosting-sites__form-note">
                            Point the domain's DNS A record to this server before requesting a certificate. Let's Encrypt will verify the hostname over HTTP.
                        </p>
                        <div className="form-group">
                            <Label htmlFor="hosting-ssl-email">Certificate contact email</Label>
                            <Input
                                id="hosting-ssl-email"
                                type="email"
                                value={sslEmail}
                                onChange={(event) => setSslEmail(event.target.value)}
                                placeholder="you@example.com"
                            />
                            <span className="form-help">Optional when the panel administrator has already configured a default ACME contact.</span>
                        </div>
                    </div>
                    <div className="modal-footer">
                        <Button type="button" variant="ghost" onClick={() => setSslModalOpen(false)} disabled={enablingSsl}>Cancel</Button>
                        <Button type="submit" disabled={enablingSsl}>
                            {enablingSsl ? 'Requesting certificate…' : 'Request SSL certificate'}
                        </Button>
                    </div>
                </form>
            </Modal>
        </PageLayout>
    );
};

export default HostingSites;
