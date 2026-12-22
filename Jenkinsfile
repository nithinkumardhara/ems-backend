// pipeline {

//     agent {
//         label 'windows-docker-fastapi'
//     }

//     options {
//         timestamps()
//         disableConcurrentBuilds()
//         skipDefaultCheckout(true)
//     }

//     environment {
//         IMAGE_NAME = 'nithinvajra/ems-backend'
//     }

//     stages {
//         // STAGE 1: CHECKOUT SOURCE CODE
//         stage('Checkout Source Code') {

//             steps {

//                 checkout scm

//                 script {
//                     env.IMAGE_TAG = env.BUILD_NUMBER
//                 }

//                 echo 'GitHub source code downloaded successfully'
//                 echo "Docker image tag: ${env.IMAGE_TAG}"
//             }
//         }

//         // STAGE 2: BUILD DOCKER IMAGE
//         stage('Build Docker Image') {

//             steps {

//                 bat '''
//                     @echo off

//                     echo Checking Docker connection...

//                     docker version

//                     if errorlevel 1 exit /b 1

//                     echo Building FastAPI Docker image...

//                     docker build --pull -t %IMAGE_NAME%:%IMAGE_TAG% .

//                     if errorlevel 1 exit /b 1

//                     echo Docker image built successfully.
//                 '''
//             }
//         }

//         // STAGE 3: LOGIN AND PUSH TO DOCKER HUB
//        stage('Push Docker Image') {
//             steps {
//                 withCredentials([
//                     usernamePassword(
//                         credentialsId: 'dockerhub-credentials',
//                         usernameVariable: 'DOCKER_HUB_USERNAME',
//                         passwordVariable: 'DOCKER_HUB_PASSWORD'
//                     )
//                 ]) {
//                     powershell '''
//                         $ErrorActionPreference = "Stop"

//                         $username = $env:DOCKER_HUB_USERNAME.Trim()
//                         $password = $env:DOCKER_HUB_PASSWORD.Trim()

//                         Write-Host "Checking Jenkins credential binding..."
//                         Write-Host "Docker Hub username: $username"
//                         Write-Host "Token received: $(if ($password.Length -gt 0) { 'YES' } else { 'NO' })"
//                         Write-Host "Token length: $($password.Length)"

//                         if ([string]::IsNullOrWhiteSpace($username)) {
//                             throw "Docker Hub username is empty."
//                         }

//                         if ([string]::IsNullOrWhiteSpace($password)) {
//                             throw "Docker Hub token is empty."
//                         }

//                         # Write token to a temporary file without printing it.
//                         $passwordFile = Join-Path $env:TEMP (
//                             "dockerhub-" + [guid]::NewGuid().ToString("N") + ".txt"
//                         )

//                         try {
//                             Set-Content -Path $passwordFile `
//                                 -Value $password `
//                                 -NoNewline `
//                                 -Encoding ASCII

//                             Write-Host "Testing Docker Hub authentication..."

//                             # Use CMD redirection to provide the token through stdin.
//                             $cmdLine = 'docker login --username "' +
//                                 $username +
//                                 '" --password-stdin < "' +
//                                 $passwordFile +
//                                 '"'

//                             & $env:ComSpec /d /c $cmdLine
//                             $loginExitCode = $LASTEXITCODE

//                             if ($loginExitCode -ne 0) {
//                                 throw "Docker Hub authentication failed. Exit code: $loginExitCode"
//                             }

//                             Write-Host "Docker Hub authentication successful."

//                             # Continue with image publishing.
//                             docker push "$env:IMAGE_NAME`:$env:IMAGE_TAG"

//                             if ($LASTEXITCODE -ne 0) {
//                                 throw "Versioned image push failed."
//                             }

//                             docker tag "$env:IMAGE_NAME`:$env:IMAGE_TAG" "$env:IMAGE_NAME`:latest"

//                             if ($LASTEXITCODE -ne 0) {
//                                 throw "Image tagging failed."
//                             }

//                             docker push "$env:IMAGE_NAME`:latest"

//                             if ($LASTEXITCODE -ne 0) {
//                                 throw "Latest image push failed."
//                             }

//                             Write-Host "Both images pushed successfully."
//                         }
//                         finally {
//                             if (Test-Path $passwordFile) {
//                                 Remove-Item $passwordFile -Force
//                             }
//                         }
//                     '''
//                 }
//             }
//         }

//         STAGE 4: DEPLOY FASTAPI APPLICATION
//         stage('Deploy to Host') {
//             steps {
//                 powershell '''
//                     $ErrorActionPreference = "Stop"

//                     $deployScript = "C:\\EMS\\scripts\\deploy.ps1"
//                     if (-not (Test-Path $deployScript)) {
//                         throw "Deployment script not found: $deployScript"
//                     }

//                     & $deployScript `
//                         -ImageName $env:IMAGE_NAME `
//                         -ImageTag  $env:IMAGE_TAG
//                 '''
//             }
//         }

//     }

//     post {

//         success {

//             echo '======================================'
//             echo 'CI/CD PIPELINE COMPLETED SUCCESSFULLY'
//             echo '======================================'

//             echo "Published image: nithinvajra/ems-backend:${env.BUILD_NUMBER}"
//         }

//         failure {

//             echo 'CI PIPELINE FAILED'
//             echo 'Please check the Jenkins Console Output.'
//         }

//         always {

//             echo 'Cleaning Docker Hub login session...'

//             bat(
//                 returnStatus: true,
//                 script: 'docker logout'
//             )

//             echo 'Pipeline execution finished.'
//         }
//     }
// }









// pipeline {
//   agent any
//   environment {
//     APP_NAME       = 'ems-backend'
//     HOST_PORT      = '8787'
//     CONTAINER_PORT = '8787'
//     IMAGE          = "${APP_NAME}:${BUILD_NUMBER}"
//   }
//   stages {
//     stage('Checkout') {
//       steps { checkout scm }
//     }
//     stage('Build Docker Image') {
//       steps { bat 'docker build -t %IMAGE% -t %APP_NAME%:latest .' }
//     }
//     stage('Deploy') {
//       steps {
//         withCredentials([file(credentialsId: 'ems-backend-env', variable: 'ENV_FILE')]) {
//           bat '''
//             docker rm -f %APP_NAME% 2>nul || (echo no old container)
//             docker run -d --name %APP_NAME% --restart unless-stopped -p %HOST_PORT%:%CONTAINER_PORT% --env-file "%ENV_FILE%" %IMAGE%
//           '''
//         }
//       }
//     }
//     stage('Verify') {
//         steps {
//             powershell '''
//                 $ErrorActionPreference = "Continue"

//                 Write-Host "Waiting for EMS container startup..."

//                 Start-Sleep -Seconds 15

//                 $containerName = $env:APP_NAME

//                 Write-Host "Checking container: $containerName"

//                 # Get actual container status
//                 $statusOutput = docker inspect `
//                     --format "{{.State.Status}}" `
//                     $containerName 2>&1

//                 $inspectExitCode = $LASTEXITCODE

//                 if ($inspectExitCode -ne 0) {

//                     Write-Host "Container does not exist!"

//                     $statusOutput | ForEach-Object {
//                         Write-Host $_
//                     }

//                     exit 1
//                 }

//                 $containerStatus = ($statusOutput | Out-String).Trim()

//                 Write-Host "Container status: $containerStatus"

//                 # Check whether container is running
//                 if ($containerStatus -ne "running") {

//                     Write-Host "Container failed to start!"

//                     Write-Host "Container logs:"

//                     $logs = docker logs --tail 100 $containerName 2>&1

//                     $logs | ForEach-Object {
//                         Write-Host $_
//                     }

//                     exit 1
//                 }

//                 Write-Host "EMS container is running successfully!"

//                 docker ps --filter "name=$containerName"

//                 if ($LASTEXITCODE -ne 0) {
//                     exit 1
//                 }
//             '''
//         }
//     }

//   }
//   post {
//     always { bat 'docker image prune -f' }
//   }
// }











pipeline {
    agent {
        label 'windows-docker'
    }

    options {
        timestamps()
        disableConcurrentBuilds()
    }

    environment {
        DOCKER_IMAGE = 'nithinvajra/ems-backend'
        CONTAINER_NAME = 'ems-api'
        APP_PORT = '8787'
        CONTAINER_PORT = '8787'
        ENV_FILE = 'C:\\EMS\\config\\.env'
    }

    stages {

        stage('Checkout') {
            steps {
                checkout scm
            }
        }

        stage('Build and Test') {
            steps {
                powershell '''
                    Write-Host "Starting application validation"

                    docker --version

                    if (!(Test-Path "Dockerfile")) {
                        throw "Dockerfile not found"
                    }

                    if (!(Test-Path "requirements.txt")) {
                        throw "requirements.txt not found"
                    }
                '''
            }
        }

        stage('Docker Build') {
            steps {
                script {
                    env.IMAGE_TAG = env.GIT_COMMIT.take(12)
                }

                powershell '''
                    docker build -t "$env:DOCKER_IMAGE`:$env:IMAGE_TAG" .
                '''
            }
        }

        stage('Docker Push') {
            steps {
                withCredentials([
                    usernamePassword(
                        credentialsId: 'dockerhub-credentials',
                        usernameVariable: 'DOCKER_USER',
                        passwordVariable: 'DOCKER_TOKEN'
                    )
                ]) {
                    powershell '''
                        $env:DOCKER_TOKEN |
                            docker login -u $env:DOCKER_USER --password-stdin

                        if ($LASTEXITCODE -ne 0) {
                            throw "Docker login failed"
                        }

                        docker push "$env:DOCKER_IMAGE`:$env:IMAGE_TAG"

                        if ($LASTEXITCODE -ne 0) {
                            throw "Docker push failed"
                        }

                        docker logout
                    '''
                }
            }
        }

        stage('Deploy') {
            steps {
                powershell '''
                    & "C:\\EMS\\scripts\\deploy.ps1" `
                        -ImageName "$env:DOCKER_IMAGE" `
                        -ImageTag "$env:IMAGE_TAG"

                    if ($LASTEXITCODE -ne 0) {
                        throw "Deployment failed"
                    }
                '''
            }
        }
    }

    post {
        success {
            echo 'Application deployment completed successfully.'
        }

        failure {
            echo 'Pipeline failed. Check the stage logs.'
        }

        always {
            echo 'Pipeline execution completed.'
        }
    }
}