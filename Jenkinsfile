pipeline {

    agent {
        label 'windows-docker-fastapi'
    }

    options {
        timestamps()
        disableConcurrentBuilds()
        skipDefaultCheckout(true)
        timeout(time: 30, unit: 'MINUTES')   // prevent hung builds
    }

    environment {
        IMAGE_NAME = 'nithinvajra/ems-backend'
        // BUILD_NUMBER is already available as env.BUILD_NUMBER
    }

    stages {

        stage('Checkout') {
            steps {
                checkout scm
                script {
                    env.IMAGE_TAG = env.BUILD_NUMBER
                }
                echo "Source checked out. Image tag: ${env.IMAGE_TAG}"
            }
        }

        stage('Build Docker Image') {
            steps {
                powershell '''
                    $ErrorActionPreference = "Stop"

                    Write-Host "Verifying Docker daemon..."
                    docker version
                    if ($LASTEXITCODE -ne 0) { throw "Docker daemon is not reachable." }

                    Write-Host "Building $env:IMAGE_NAME:$env:IMAGE_TAG ..."
                    docker build --pull -t "$env:IMAGE_NAME`:$env:IMAGE_TAG" .
                    if ($LASTEXITCODE -ne 0) { throw "Docker build failed." }

                    Write-Host "Build succeeded."
                '''
            }
        }

        stage('Push to Docker Hub') {
            steps {
                withCredentials([
                    usernamePassword(
                        credentialsId: 'dockerhub-credentials',
                        usernameVariable: 'DOCKER_HUB_USERNAME',
                        passwordVariable: 'DOCKER_HUB_PASSWORD'
                    )
                ]) {
                    powershell '''
                        $ErrorActionPreference = "Stop"

                        $username = $env:DOCKER_HUB_USERNAME.Trim()
                        $password = $env:DOCKER_HUB_PASSWORD.Trim()

                        if ([string]::IsNullOrWhiteSpace($username) -or
                            [string]::IsNullOrWhiteSpace($password)) {
                            throw "Docker Hub credentials are empty."
                        }

                        # --no-store prevents Windows Credential Manager issues in CI.
                        # Pipe the token via PowerShell; --password-stdin avoids CLI exposure.
                        Write-Host "Authenticating to Docker Hub..."
                        $password | docker login `
                            --username $username `
                            --password-stdin `
                            --no-store

                        if ($LASTEXITCODE -ne 0) {
                            throw "Docker Hub login failed."
                        }

                        $tagged   = "$env:IMAGE_NAME`:$env:IMAGE_TAG"
                        $latest   = "$env:IMAGE_NAME`:latest"

                        Write-Host "Pushing $tagged ..."
                        docker push $tagged
                        if ($LASTEXITCODE -ne 0) { throw "Versioned image push failed." }

                        Write-Host "Tagging and pushing $latest ..."
                        docker tag $tagged $latest
                        if ($LASTEXITCODE -ne 0) { throw "Image tagging failed." }

                        docker push $latest
                        if ($LASTEXITCODE -ne 0) { throw "Latest image push failed." }

                        Write-Host "Image published successfully."
                    '''
                }
            }
        }

        stage('Deploy to Host') {
            steps {
                powershell '''
                    $ErrorActionPreference = "Stop"

                    $deployScript = "C:\\EMS\\scripts\\deploy.ps1"
                    if (-not (Test-Path $deployScript)) {
                        throw "Deployment script not found: $deployScript"
                    }

                    & $deployScript `
                        -ImageName $env:IMAGE_NAME `
                        -ImageTag  $env:IMAGE_TAG
                '''
            }
        }
    }

    post {
        success {
            echo '======================================'
            echo 'CI/CD PIPELINE COMPLETED SUCCESSFULLY'
            echo "Published: nithinvajra/ems-backend:${env.BUILD_NUMBER}"
            echo '======================================'
        }
        failure {
            echo 'CI PIPELINE FAILED — check console output above.'
        }
        always {
            // With --no-store, logout is usually unnecessary, but it keeps the
            // Docker config clean on shared agents. Ignore errors intentionally.
            bat(returnStatus: true, script: 'docker logout')
        }
    }
}