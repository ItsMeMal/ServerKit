// Customer shared-hosting sites and available PHP runtimes.

export async function getHostingSites() {
    return this.request('/hosting/sites');
}

export async function getHostingPhpVersions() {
    return this.request('/hosting/php-versions');
}

export async function createHostingSite(data) {
    return this.request('/hosting/sites', {
        method: 'POST',
        body: data,
    });
}

export async function publishHostingSite(siteId) {
    return this.request(`/hosting/sites/${siteId}/publish`, {
        method: 'POST',
    });
}


export async function getHostingDatabases() {
    return this.request('/hosting/databases');
}

export async function createHostingDatabase(data) {
    return this.request('/hosting/databases', {
        method: 'POST',
        body: data,
    });
}

export async function revealHostingDatabaseCredentials(databaseId) {
    return this.request(`/hosting/databases/${databaseId}/credentials`, {
        method: 'POST',
    });
}

export async function deleteHostingDatabase(databaseId) {
    return this.request(`/hosting/databases/${databaseId}`, {
        method: 'DELETE',
    });
}
